"""Tests pour le calendrier de l'Avent (database + cog)."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from cogs.advent import format_calendar_grid, pick_advent_reward
from database import Database


def test_advent_db_open_and_list(tmp_path) -> None:
    db = Database(str(tmp_path / "advent_test.db"))
    try:
        assert db.get_advent_days(1, 42, 2026) == []
        assert db.open_advent_day(1, 42, 2026, 1, "Cookies (+100 XP)") is True
        assert db.open_advent_day(1, 42, 2026, 1, "Cookies (+100 XP)") is False
        assert db.open_advent_day(1, 42, 2026, 24, "Grand Cadeau (+1000 XP)") is True
        assert db.get_advent_days(1, 42, 2026) == [1, 24]
    finally:
        db.close()


def test_pick_advent_reward_and_grid() -> None:
    label, xp = pick_advent_reward(24)
    assert xp == 1000
    assert "RÉVEILLON" in label

    label_normal, xp_normal = pick_advent_reward(3)
    assert xp_normal > 0
    assert isinstance(label_normal, str)

    grid = format_calendar_grid([1, 24])
    assert "`01`✅" in grid
    assert "`24`✅" in grid
    assert "`02`🎁" in grid
