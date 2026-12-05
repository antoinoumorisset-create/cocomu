"""Tests des profils IA (/ai-profil) et de leur branchement dans les événements."""
from __future__ import annotations

import types
import unittest

import discord
from discord.ext import commands

from cogs.aiprofile import AIProfileCog
from cogs.events import Events


def _profile(**overrides):
    data = {
        "id": 1,
        "guild_id": 10,
        "name": "Nova",
        "system_prompt": "Tu es Nova.",
        "trigger_type": "prefix",
        "trigger_value": "nova:",
        "use_webhook": 1,
        "avatar_url": "",
        "created_by": 0,
        "created_at": 0.0,
    }
    data.update(overrides)
    return data


class _FakeDB:
    def __init__(self, profiles=None) -> None:
        self.profiles = profiles or []

    def get_ai_profiles(self, guild_id: int):
        return list(self.profiles)


class _FakeMessage:
    def __init__(self, content: str, *, guild_id: int = 10, channel_id: int = 20) -> None:
        self.content = content
        self.guild = types.SimpleNamespace(id=guild_id)
        self.channel = types.SimpleNamespace(id=channel_id)
        self.reference = None


class TestAIProfileRegistration(unittest.IsolatedAsyncioTestCase):
    async def test_group_and_subcommands_are_registered(self) -> None:
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        try:
            await bot.add_cog(AIProfileCog(bot))
            group = bot.tree.get_command("ai-profil")
            self.assertIsNotNone(group)
            self.assertEqual(
                sorted(cmd.name for cmd in group.commands),
                ["creer", "liste", "modifier", "supprimer"],
            )
        finally:
            await bot.close()


class TestMatchAIProfile(unittest.IsolatedAsyncioTestCase):
    def _cog(self, profiles):
        bot = types.SimpleNamespace(db=_FakeDB(profiles))
        return Events(bot)

    def test_matches_prefix_trigger(self) -> None:
        cog = self._cog([_profile()])
        matched, prompt = cog._match_ai_profile(_FakeMessage("nova: salut"))
        self.assertIsNotNone(matched)
        self.assertEqual(prompt, "salut")

    def test_matches_name_trigger_and_strips_it(self) -> None:
        cog = self._cog([_profile(trigger_type="mention")])
        matched, prompt = cog._match_ai_profile(_FakeMessage("Nova tu es là ?"))
        self.assertIsNotNone(matched)
        self.assertNotIn("nova", prompt.lower())

    def test_matches_dedicated_channel(self) -> None:
        cog = self._cog([_profile(trigger_type="channel", trigger_value="20")])
        matched, prompt = cog._match_ai_profile(_FakeMessage("bonjour", channel_id=20))
        self.assertIsNotNone(matched)
        self.assertEqual(prompt, "bonjour")

    def test_returns_none_when_nothing_matches(self) -> None:
        cog = self._cog([_profile()])
        matched, _ = cog._match_ai_profile(_FakeMessage("bonjour tout le monde"))
        self.assertIsNone(matched)


if __name__ == "__main__":
    unittest.main()
