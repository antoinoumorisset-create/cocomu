"""Lecture limitée des statistiques matérielles du PC qui héberge le bot."""
from __future__ import annotations

import asyncio
import ctypes
import re
import sys
import time
from ctypes import wintypes


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", wintypes.BYTE),
        ("BatteryFlag", wintypes.BYTE),
        ("BatteryLifePercent", wintypes.BYTE),
        ("SystemStatusFlag", wintypes.BYTE),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class _FileTime(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    def as_int(self) -> int:
        return (self.dwHighDateTime << 32) | self.dwLowDateTime


_PC_REQUEST = re.compile(
    r"\b(batt?er\w*|ram|mémoire vive|memoire vive|processeur|cpu)\b",
    re.IGNORECASE,
)
_STATUS_INTENT = re.compile(
    r"\b(pourcent\w*|utilis\w*|charge|niveau|état|etat|stat\w*|ressources?|"
    r"consommation|combien|reste\w*|actuel\w*)\b|%",
    re.IGNORECASE,
)


def is_pc_status_request(text: str) -> bool:
    """Repère les questions sur la batterie, la RAM ou le processeur."""
    return bool(_PC_REQUEST.search(text) and _STATUS_INTENT.search(text))


def _read_cpu_percent(sample_seconds: float) -> float:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_system_times = kernel32.GetSystemTimes
    get_system_times.argtypes = [
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
        ctypes.POINTER(_FileTime),
    ]
    get_system_times.restype = wintypes.BOOL

    def snapshot() -> tuple[int, int]:
        idle, kernel, user = _FileTime(), _FileTime(), _FileTime()
        if not get_system_times(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            raise ctypes.WinError(ctypes.get_last_error())
        return kernel.as_int() + user.as_int(), idle.as_int()

    total_before, idle_before = snapshot()
    time.sleep(sample_seconds)
    total_after, idle_after = snapshot()
    total_delta = total_after - total_before
    if total_delta <= 0:
        return 0.0
    busy_delta = total_delta - (idle_after - idle_before)
    return max(0.0, min(100.0, busy_delta * 100.0 / total_delta))


async def get_pc_status() -> str:
    """Retourne seulement RAM, charge CPU et niveau de batterie du PC hôte."""
    if sys.platform != "win32":
        raise RuntimeError("La lecture des statistiques PC est disponible sur Windows.")

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    memory = _MemoryStatusEx()
    memory.dwLength = ctypes.sizeof(memory)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
        raise ctypes.WinError(ctypes.get_last_error())

    cpu_percent = await asyncio.to_thread(_read_cpu_percent, 0.5)
    power = _SystemPowerStatus()
    get_power_status = kernel32.GetSystemPowerStatus
    get_power_status.argtypes = [ctypes.POINTER(_SystemPowerStatus)]
    get_power_status.restype = wintypes.BOOL
    if not get_power_status(ctypes.byref(power)):
        raise ctypes.WinError(ctypes.get_last_error())

    ram_used_gb = (memory.ullTotalPhys - memory.ullAvailPhys) / (1024**3)
    ram_total_gb = memory.ullTotalPhys / (1024**3)
    battery = (
        f"{power.BatteryLifePercent}%"
        if power.BatteryLifePercent != 255
        else "indisponible (PC sans batterie ou capteur absent)"
    )
    return (
        "📊 **État du PC qui héberge le bot**\n"
        f"🔋 Batterie : **{battery}**\n"
        f"🧠 RAM : **{memory.dwMemoryLoad}%** utilisée "
        f"({ram_used_gb:.1f}/{ram_total_gb:.1f} Go)\n"
        f"⚙️ Processeur : **{cpu_percent:.0f}%** utilisé "
        "(mesure sur 0,5 seconde)"
    )
