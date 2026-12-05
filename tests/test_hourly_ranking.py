from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from cogs.hourly_ranking import HourlyRanking
from database import Database


class TestHourlyActivityDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(str(Path(self.tmp.name) / "ranking.db"))

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_messages_games_and_global_activity_are_ranked_by_hour(self) -> None:
        bucket = Database.hour_bucket(1000)

        self.db.record_hourly_message(1, 10, bucket + 10)
        self.db.record_hourly_message(1, 10, bucket + 20)
        self.db.record_hourly_message(1, 11, bucket + 30)
        self.db.record_hourly_game_session(1, 11, "Minecraft", bucket + 600, bucket + 900)
        self.db.record_hourly_game_session(1, 12, "Valorant", bucket + 700, bucket + 1300)

        ranking = self.db.get_hourly_ranking(1, bucket, 5)

        self.assertEqual(ranking["hour_bucket"], bucket)
        self.assertEqual([row["user_id"] for row in ranking["messages"]], [10, 11])
        self.assertEqual([row["messages"] for row in ranking["messages"]], [2, 1])
        self.assertEqual([row["user_id"] for row in ranking["games"]], [12, 11])
        self.assertEqual([row["game_minutes"] for row in ranking["games"]], [10, 5])
        self.assertEqual([row["user_id"] for row in ranking["active"]], [12, 11, 10])
        self.assertEqual([row["score"] for row in ranking["active"]], [10, 6, 2])
        self.assertEqual(ranking["games"][0]["games"], ["Valorant"])

    def test_game_session_is_split_at_the_hour_boundary(self) -> None:
        bucket = Database.hour_bucket(1000)
        self.db.record_hourly_game_session(1, 10, "Minecraft", bucket + 3500, bucket + 3700)

        current = self.db.get_hourly_ranking(1, bucket, 5)
        following = self.db.get_hourly_ranking(1, bucket + 3600, 5)

        self.assertEqual(current["games"][0]["game_seconds"], 100)
        self.assertEqual(following["games"][0]["game_seconds"], 100)


class TestHourlyRankingPublication(unittest.IsolatedAsyncioTestCase):
    async def test_publishes_the_previous_hour_when_enabled(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())
        guild = SimpleNamespace(
            id=1,
            get_channel=lambda channel_id: channel if channel_id == 42 else None,
            fetch_channel=AsyncMock(),
            get_member=lambda user_id: None,
        )
        config = {
            (1, "hourly_ranking_enabled"): "true",
            (1, "hourly_ranking_channel_id"): "42",
        }
        ranking = {
            "hour_bucket": 3600,
            "active": [{"user_id": 10, "score": 4, "messages": 2, "game_minutes": 2}],
            "games": [{"user_id": 10, "game_minutes": 2, "games": ["Minecraft"]}],
            "messages": [{"user_id": 10, "messages": 2, "game_minutes": 2}],
        }
        db = SimpleNamespace(
            get_config=lambda guild_id, key, default=None: config.get((guild_id, key), default),
            get_hourly_ranking=Mock(return_value=ranking),
            prune_hourly_activity=Mock(),
            hour_bucket=Database.hour_bucket,
        )
        cog = object.__new__(HourlyRanking)
        cog.bot = SimpleNamespace(guilds=[guild], db=db)

        sent = await cog.publish_rankings(now=7200)

        self.assertEqual(sent, 1)
        db.get_hourly_ranking.assert_called_once_with(1, 3600, 5)
        channel.send.assert_awaited_once()
        embed = channel.send.await_args.kwargs["embed"]
        self.assertIn("Classement horaire", embed.title)
        self.assertEqual(len(embed.fields), 3)
        db.prune_hourly_activity.assert_called_once_with()

    async def test_does_not_publish_when_disabled(self) -> None:
        channel = SimpleNamespace(send=AsyncMock())
        guild = SimpleNamespace(
            id=1,
            get_channel=lambda channel_id: channel if channel_id == 42 else None,
            fetch_channel=AsyncMock(),
            get_member=lambda user_id: None,
        )
        db = SimpleNamespace(
            get_config=lambda guild_id, key, default=None: default,
            get_hourly_ranking=Mock(),
            prune_hourly_activity=Mock(),
            hour_bucket=Database.hour_bucket,
        )
        cog = object.__new__(HourlyRanking)
        cog.bot = SimpleNamespace(guilds=[guild], db=db)

        sent = await cog.publish_rankings(now=7200)

        self.assertEqual(sent, 0)
        channel.send.assert_not_awaited()
        db.get_hourly_ranking.assert_not_called()
