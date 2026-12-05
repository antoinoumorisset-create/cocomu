"""Tests de persistance des rappels récurrents."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from database import Database


class TestRecurringReminders(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(str(Path(self.temp_dir.name) / "test.sqlite3"))

    def tearDown(self) -> None:
        self.db.close()
        self.temp_dir.cleanup()

    def test_reminder_is_persisted_and_reconfigured_per_guild(self) -> None:
        self.db.set_recurring_reminder(10, 20, "Premier message", 5, 30)
        self.db.set_recurring_reminder(10, 21, "Message modifié", 15, 31)

        row = self.db._conn.execute(
            "SELECT * FROM recurring_reminders WHERE guild_id = ?", (10,)
        ).fetchone()
        self.assertEqual(row["channel_id"], 21)
        self.assertEqual(row["message"], "Message modifié")
        self.assertEqual(row["interval_minutes"], 15)
        self.assertEqual(row["created_by"], 31)

    def test_due_reminder_can_be_rescheduled_and_stopped(self) -> None:
        self.db.set_recurring_reminder(10, 20, "À envoyer", 5, 30)
        self.db.reschedule_recurring_reminder(10, time.time() - 1)
        self.assertEqual(len(self.db.get_due_recurring_reminders()), 1)

        self.db.reschedule_recurring_reminder(10, time.time() + 3600)
        self.assertEqual(self.db.get_due_recurring_reminders(), [])
        self.assertTrue(self.db.remove_recurring_reminder(10))
        self.assertFalse(self.db.remove_recurring_reminder(10))


if __name__ == "__main__":
    unittest.main()