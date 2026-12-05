"""Tests de la commande /image et du quota journalier."""
from __future__ import annotations

import datetime
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cogs.image_backend import GeneratedImage
from cogs.imagegen import ImageGen
from database import Database

DB_PATH = Path(__file__).resolve().parent.parent / "test_imagegen.db"
TODAY = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def make_interaction(user_id: int = 42) -> SimpleNamespace:
    return SimpleNamespace(
        user=SimpleNamespace(id=user_id, display_name="TestUser", name="testuser"),
        guild_id=123,
        response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )


class TestImageQuota(unittest.TestCase):
    def setUp(self) -> None:
        if DB_PATH.exists():
            DB_PATH.unlink()
        self.db = Database(path=str(DB_PATH))

    def tearDown(self) -> None:
        self.db.close()
        if DB_PATH.exists():
            DB_PATH.unlink()

    def test_one_image_per_user_per_day(self) -> None:
        self.assertEqual(self.db.get_image_usage(1, TODAY), 0)
        self.assertTrue(self.db.reserve_image_quota(1, TODAY, 1))
        self.assertEqual(self.db.get_image_usage(1, TODAY), 1)
        self.assertFalse(self.db.reserve_image_quota(1, TODAY, 1))
        # Un autre utilisateur n'est pas affecté.
        self.assertTrue(self.db.reserve_image_quota(2, TODAY, 1))
        # Le jour suivant est indépendant.
        self.assertTrue(self.db.reserve_image_quota(1, "2999-01-01", 1))

    def test_refund_restores_quota(self) -> None:
        self.assertTrue(self.db.reserve_image_quota(1, TODAY, 1))
        self.db.refund_image_quota(1, TODAY)
        self.assertEqual(self.db.get_image_usage(1, TODAY), 0)
        self.assertTrue(self.db.reserve_image_quota(1, TODAY, 1))

    def test_reset_clears_quota(self) -> None:
        self.assertTrue(self.db.reserve_image_quota(1, TODAY, 1))
        self.assertEqual(self.db.reset_image_usage(1, TODAY), 1)
        self.assertEqual(self.db.get_image_usage(1, TODAY), 0)
        self.assertTrue(self.db.reserve_image_quota(1, TODAY, 1))


class TestImageCommand(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        if DB_PATH.exists():
            DB_PATH.unlink()
        self.db = Database(path=str(DB_PATH))
        self.cog = ImageGen(SimpleNamespace(db=self.db))

    async def asyncTearDown(self) -> None:
        self.db.close()
        if DB_PATH.exists():
            DB_PATH.unlink()

    async def test_generates_image_and_consumes_quota(self) -> None:
        interaction = make_interaction()
        image = GeneratedImage(b"\xff\xd8\xff\xe0test", "Pollinations", "flux")
        with patch(
            "cogs.imagegen.generate_image", new=AsyncMock(return_value=image)
        ) as generate:
            await self.cog.image.callback(self.cog, interaction, "un chat")

        generate.assert_awaited_once()
        interaction.response.defer.assert_awaited_once()
        kwargs = interaction.followup.send.await_args.kwargs
        self.assertIsNotNone(kwargs.get("file"))
        self.assertIsNotNone(kwargs.get("embed"))
        self.assertEqual(self.db.get_image_usage(42, TODAY), 1)

    async def test_second_generation_same_day_is_blocked(self) -> None:
        interaction = make_interaction()
        image = GeneratedImage(b"\xff\xd8\xff\xe0test", "Pollinations", "flux")
        with patch("cogs.imagegen.generate_image", new=AsyncMock(return_value=image)):
            await self.cog.image.callback(self.cog, interaction, "un chat")
        second = make_interaction()
        with patch("cogs.imagegen.generate_image", new=AsyncMock()) as generate:
            await self.cog.image.callback(self.cog, second, "un chien")
        generate.assert_not_awaited()
        self.assertIn("déjà généré", second.response.send_message.await_args.args[0])

    async def test_failed_generation_refunds_quota(self) -> None:
        interaction = make_interaction()
        with patch(
            "cogs.imagegen.generate_image",
            new=AsyncMock(side_effect=RuntimeError("provider down")),
        ):
            await self.cog.image.callback(self.cog, interaction, "un chat")
        self.assertEqual(self.db.get_image_usage(42, TODAY), 0)
        self.assertIn("Impossible", interaction.followup.send.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
