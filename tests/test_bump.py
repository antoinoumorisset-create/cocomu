"""Tests de persistance du système de bump."""
from __future__ import annotations

import inspect
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from database import Database
from cogs.bump import Bump, bump_reminder_is_due, bump_call_is_due


class TestBumpDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(str(Path(self.temp_dir.name) / "test.sqlite3"))

    def tearDown(self) -> None:
        self.db.close()
        self.temp_dir.cleanup()

    def test_reminder_upsert_keeps_one_row_per_guild(self) -> None:
        self.db.set_bump_channel(123, 456)
        self.db.set_bump_reminder(123, 456)
        self.db.set_bump_reminder(123, 789)

        reminders = self.db.get_bump_reminders()
        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0]["channel_id"], 789)

    def test_record_bump_resets_reminder_time(self) -> None:
        self.db.set_bump_channel(123, 456)
        self.db.set_bump_reminder(123, 456)
        with self.db._lock:
            self.db._conn.execute(
                "UPDATE bump_reminders SET last_reminder = 1 WHERE guild_id = ?", (123,)
            )
            self.db._conn.commit()

        self.db.record_bump(123)

        reminder = self.db.get_bump_reminders()[0]
        self.assertGreaterEqual(reminder["last_reminder"], time.time() - 2)

    def test_reset_bump_system_removes_every_registered_server_and_stats(self) -> None:
        self.db.set_bump_channel(123, 456)
        self.db.set_bump_reminder(123, 456)
        self.db.record_bump(123, 101)
        self.db.set_bump_channel(999, 888)
        self.db.set_bump_reminder(999, 888)
        self.db.set_config_immediate(123, "bump_cooldown_seconds", 300)

        removed = self.db.reset_bump_system()

        self.assertEqual(removed, 2)
        self.assertIsNone(self.db.get_bump_data(123))
        self.assertEqual(self.db.get_bump_reminders(), [])
        self.assertEqual(self.db.get_bumpers_leaderboard(123), [])
        self.assertEqual(self.db.get_config(123, "bump_cooldown_seconds"), None)

    def test_bumper_leaderboard_counts_members_per_server(self) -> None:
        self.db.set_bump_channel(123, 456)
        self.db.record_bump(123, 101)
        self.db.record_bump(123, 101)
        self.db.record_bump(123, 202)
        self.db.record_bump(999, 101)

        rows = self.db.get_bumpers_leaderboard(123)
        self.assertEqual([(row["user_id"], row["bump_count"]) for row in rows], [(101, 2), (202, 1)])

    def test_bumper_leaderboard_is_limited_to_top_ten(self) -> None:
        for user_id in range(1, 13):
            for _ in range(user_id):
                self.db.record_bump(123, user_id)

        rows = self.db.get_bumpers_leaderboard(123, 50)
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0]["user_id"], 12)
        self.assertEqual(rows[-1]["user_id"], 3)

    def test_bump_cooldown_is_saved_before_database_reopens(self) -> None:
        path = Path(self.temp_dir.name) / "test.sqlite3"
        self.db.set_config_immediate(123, "bump_cooldown_seconds", 1800)

        reopened = Database(str(path))
        try:
            bump = object.__new__(Bump)
            bump.db = reopened
            self.assertEqual(bump.get_bump_cooldown(123), 1800)
        finally:
            reopened.close()

    def test_reminder_repeats_on_each_updated_cooldown_until_next_bump(self) -> None:
        self.assertTrue(bump_reminder_is_due(now=1300, last_bump=1000, last_reminder=1000, cooldown=300))
        self.assertFalse(bump_reminder_is_due(now=1300, last_bump=1000, last_reminder=1000, cooldown=600))
        self.assertFalse(bump_reminder_is_due(now=1300, last_bump=1300, last_reminder=1300, cooldown=300))

    def test_one_minute_reminder_is_due_before_the_bump(self) -> None:
        # Dernier bump à 1000, délai 300 s → bump possible à 1300, rappel à 1240
        self.assertFalse(bump_call_is_due(now=1239, last_bump=1000, last_call=0, cooldown=300))
        self.assertTrue(bump_call_is_due(now=1240, last_bump=1000, last_call=0, cooldown=300))
        self.assertTrue(bump_call_is_due(now=1299, last_bump=1000, last_call=0, cooldown=300))
        self.assertFalse(bump_call_is_due(now=1300, last_bump=1000, last_call=0, cooldown=300))
        # Déjà envoyé pour ce cycle
        self.assertFalse(bump_call_is_due(now=1260, last_bump=1000, last_call=1240, cooldown=300))
        # Nouveau cycle après un bump manuel
        self.assertTrue(bump_call_is_due(now=1540, last_bump=1300, last_call=1240, cooldown=300))
        # Délai trop court pour un rappel à 1 minute
        self.assertFalse(bump_call_is_due(now=1050, last_bump=1000, last_call=0, cooldown=60))

    def test_legacy_duplicate_reminders_are_migrated(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        connection = sqlite3.connect(legacy_path)
        connection.execute(
            "CREATE TABLE bump_reminders ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, "
            "channel_id INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, "
            "last_reminder REAL NOT NULL DEFAULT 0)"
        )
        connection.executemany(
            "INSERT INTO bump_reminders (guild_id, channel_id) VALUES (?, ?)",
            [(123, 456), (123, 789)],
        )
        connection.commit()
        connection.close()

        legacy_db = Database(str(legacy_path))
        try:
            rows = legacy_db._conn.execute(
                "SELECT guild_id, channel_id FROM bump_reminders"
            ).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["channel_id"], 789)
            legacy_db.set_bump_channel(123, 456)
            legacy_db.set_bump_reminder(123, 456)
        finally:
            legacy_db.close()


class TestAutomaticBumpReminders(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_available_reminder_is_sent(self) -> None:
        last_bump = time.time() - 301  # délai de 300 s : le bump est disponible
        channel = SimpleNamespace(
            send=AsyncMock(),
            permissions_for=lambda me: SimpleNamespace(send_messages=True),
        )
        guild = SimpleNamespace(
            id=123,
            name="Mon Serveur",
            me=object(),
            get_channel=lambda channel_id: channel if channel_id == 456 else None,
        )
        db = SimpleNamespace(
            get_bump_reminders=Mock(return_value=[{
                "guild_id": 123,
                "channel_id": 456,
                "last_reminder": 0,
                "last_notice": 0,
                "last_call": 0,
            }]),
            get_bump_data=Mock(return_value={
                "last_bump": last_bump,
                "description": "",
                "invite_url": "",
            }),
            get_config=Mock(
                side_effect=lambda guild_id, key, default=None: (
                    300 if key == "bump_cooldown_seconds" else default
                )
            ),
            update_bump_reminder_time=Mock(),
            update_bump_notice_time=Mock(),
            update_bump_call_time=Mock(),
            record_bump=Mock(),
        )
        cog = object.__new__(Bump)
        cog.db = db
        cog.bot = SimpleNamespace(
            get_guild=lambda guild_id: guild if guild_id == 123 else None
        )

        with patch("cogs.bump.BUMP_REMINDERS_ENABLED", True):
            await cog.send_automatic_bumps()

        channel.send.assert_awaited_once()
        message = channel.send.await_args.args[0]
        self.assertIn("Le bump est disponible", message)
        self.assertNotIn("imminent", message.lower())
        self.assertNotIn("Plus qu'1 minute", message)
        db.update_bump_reminder_time.assert_called_once_with(123)
        db.update_bump_notice_time.assert_not_called()
        db.update_bump_call_time.assert_not_called()
        db.record_bump.assert_not_called()

    async def test_automatic_reminders_are_off_by_default(self) -> None:
        db = SimpleNamespace(get_bump_reminders=Mock())
        cog = object.__new__(Bump)
        cog.db = db
        cog.bot = SimpleNamespace()

        with patch("cogs.bump.BUMP_REMINDERS_ENABLED", False):
            await cog.send_automatic_bumps()

        db.get_bump_reminders.assert_not_called()

    def test_config_command_has_no_pre_notification_parameter(self) -> None:
        params = inspect.signature(Bump.config_bump.callback).parameters
        self.assertIn("temps_minutes", params)
        self.assertNotIn("notification_minutes", params)


if __name__ == "__main__":
    unittest.main()
