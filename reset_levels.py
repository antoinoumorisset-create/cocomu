r"""Réinitialise tous les niveaux / XP / badges de tous les serveurs.

Utilisation :
    venv\Scripts\python reset_levels.py

Une sauvegarde horodatée de la base est créée avant toute suppression.
Le bot doit être arrêté pendant l'exécution, sinon son cache XP peut
réécrire les données quelques secondes plus tard.
"""
from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

from config import DATABASE_PATH

TABLES = ("xp", "voice_xp", "badges")


def main() -> int:
    db_path = Path(DATABASE_PATH)
    if not db_path.exists():
        print(f"Base introuvable : {db_path}", file=sys.stderr)
        return 1

    backup = db_path.with_name(f"{db_path.stem}_backup_niveaux_{int(time.time())}{db_path.suffix}")
    source = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    destination = sqlite3.connect(str(backup))
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    print(f"Sauvegarde créée : {backup}")

    conn = sqlite3.connect(str(db_path))
    try:
        counts = {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in TABLES
        }
        print("Avant :", counts)

        with conn:
            for table in TABLES:
                conn.execute(f"DELETE FROM {table}")

        after = {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in TABLES
        }
        print("Après :", after)
    finally:
        conn.close()

    print("Tous les niveaux, XP, suivi vocal et badges ont été réinitialisés.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
