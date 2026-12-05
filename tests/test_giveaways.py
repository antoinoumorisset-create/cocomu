from __future__ import annotations

import sqlite3
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import discord

from cogs.community import Community
from database import Database


def make_db() -> Database:
    db = object.__new__(Database)
    db._lock = threading.Lock()
    db._conn = sqlite3.connect(":memory:")
    db._conn.row_factory = sqlite3.Row
    db._conn.execute(
        """
        CREATE TABLE giveaways (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL UNIQUE,
            prize TEXT NOT NULL,
            winners INTEGER NOT NULL,
            end_at REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            host_id INTEGER NOT NULL,
            participants TEXT NOT NULL DEFAULT '',
            winner_ids TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL DEFAULT 0
        )
        """
    )
    db._conn.execute(
        "INSERT INTO giveaways (guild_id, channel_id, message_id, prize, winners, end_at, host_id) "
        "VALUES (1, 2, 3, 'Lot', 1, 9999999999, 4)"
    )
    db._conn.commit()
    return db


class TestGiveawayParticipants(unittest.TestCase):
    def test_add_participant_reads_status_and_participants(self):
        db = make_db()
        self.assertTrue(db.add_giveaway_participant(3, 5))
        self.assertFalse(db.add_giveaway_participant(3, 5))

        row = db.get_giveaway_by_message(3)
        self.assertEqual(row["participants"], "5")

    def test_ended_giveaway_rejects_participants(self):
        db = make_db()
        db._conn.execute("UPDATE giveaways SET status = 'ended' WHERE message_id = 3")
        db._conn.commit()
        self.assertFalse(db.add_giveaway_participant(3, 5))


class TestFinishGiveaway(unittest.IsolatedAsyncioTestCase):
    async def test_sqlite_row_can_be_finished(self):
        db = make_db()
        db._conn.execute("UPDATE giveaways SET participants = '5' WHERE message_id = 3")
        db._conn.commit()
        row = db.get_giveaway_by_message(3)

        member = SimpleNamespace(mention="<@5>")
        message = SimpleNamespace(reply=AsyncMock())
        channel = MagicMock(spec=discord.TextChannel)
        channel.fetch_message = AsyncMock(return_value=message)
        guild = SimpleNamespace(
            get_channel=lambda channel_id: channel,
            get_member=lambda user_id: member if user_id == 5 else None,
        )
        cog = object.__new__(Community)
        cog.bot = SimpleNamespace(
            db=SimpleNamespace(end_giveaway=Mock()),
            get_guild=lambda guild_id: guild,
        )

        await cog._finish_giveaway(row)

        cog.bot.db.end_giveaway.assert_called_once_with(row["id"])
        message.reply.assert_awaited_once()
        self.assertIn("<@5>", message.reply.await_args.args[0])


class TestGiveawayManagement(unittest.TestCase):
    def test_giveaway_crud_helpers(self):
        db = make_db()
        self.assertEqual(db.get_giveaway(1)["prize"], "Lot")
        self.assertEqual(db.get_giveaway_by_id(1)["id"], 1)

        self.assertTrue(db.update_giveaway(1, prize="Nouveau lot", winners=3))
        row = db.get_giveaway(1)
        self.assertEqual(row["prize"], "Nouveau lot")
        self.assertEqual(row["winners"], 3)

        self.assertTrue(db.add_giveaway_participant(3, 5))
        self.assertTrue(db.add_giveaway_participant(3, 6))
        self.assertEqual(db.get_giveaway_participants(3), [5, 6])
        self.assertTrue(db.remove_giveaway_participant(3, 5))
        self.assertFalse(db.remove_giveaway_participant(3, 5))
        self.assertEqual(db.get_giveaway_participants(3), [6])

        db.set_giveaway_winners(1, [6])
        self.assertEqual(db.get_giveaway(1)["winner_ids"], "6")
        self.assertTrue(db.cancel_giveaway(1))
        self.assertEqual(db.get_giveaway(1)["status"], "cancelled")

    def test_get_running_giveaways(self):
        db = make_db()
        self.assertEqual([row["id"] for row in db.get_running_giveaways()], [1])
        db.cancel_giveaway(1)
        self.assertEqual(db.get_running_giveaways(), [])


class TestGiveawayCancellationAndReroll(unittest.IsolatedAsyncioTestCase):
    def make_cog(self, db):
        cog = object.__new__(Community)
        cog.bot = SimpleNamespace(db=db, get_guild=lambda guild_id: None)
        return cog

    async def test_cancel_giveaway_updates_status(self):
        db = make_db()
        cog = self.make_cog(db)
        row = db.get_giveaway(1)

        self.assertTrue(await cog._cancel_giveaway(row))
        self.assertEqual(db.get_giveaway(1)["status"], "cancelled")

    async def test_reroll_giveaway_picks_another_participant(self):
        db = make_db()
        db._conn.execute(
            "UPDATE giveaways SET status = 'ended', participants = '5,6', winner_ids = '5' "
            "WHERE message_id = 3"
        )
        db._conn.commit()
        cog = self.make_cog(db)
        row = db.get_giveaway(1)

        winners = await cog._reroll_giveaway(row)

        self.assertEqual(winners, [6])
        self.assertEqual(db.get_giveaway(1)["winner_ids"], "6")

    async def test_reroll_requires_ended_giveaway(self):
        db = make_db()
        cog = self.make_cog(db)
        self.assertEqual(await cog._reroll_giveaway(db.get_giveaway(1)), [])


if __name__ == "__main__":
    unittest.main()
