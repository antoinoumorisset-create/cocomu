from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from database import Database


class TestLeaderboardCache(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(str(Path(self.tmp.name) / "leaderboard.db"))

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_leaderboard_flushes_pending_xp_before_reading(self) -> None:
        self.db.add_xp(1, 10, 120)
        self.db.add_xp(1, 11, 60)
        self.db.add_xp(2, 10, 30)

        rows = self.db.leaderboard(1)
        self.assertEqual([row["user_id"] for row in rows], [10, 11])
        self.assertEqual([row["xp"] for row in rows], [120, 60])

    def test_global_leaderboard_flushes_pending_xp_before_reading(self) -> None:
        self.db.add_xp(1, 10, 100)
        self.db.add_xp(2, 10, 50)
        self.db.add_xp(2, 11, 200)

        rows = self.db.get_global_leaderboard()
        self.assertEqual([row["user_id"] for row in rows], [11, 10])
        self.assertEqual([row["xp"] for row in rows], [200, 150])
