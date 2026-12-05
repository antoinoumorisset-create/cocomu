"""Tests de l'admin-bot (prompt et utilitaires)."""
from __future__ import annotations

import unittest

import discord

from cogs.admin_ai import _permission_names, _split_message
from messaging.providers import OpenRouterProvider


class TestAdminHelpers(unittest.TestCase):
    def test_split_message_respects_limit(self) -> None:
        text = "\n".join(f"ligne {i}" for i in range(300))
        chunks = _split_message(text, limit=500)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 500)
        # Aucun contenu perdu (hors espaces/nouveaux de découpage)
        self.assertEqual(
            "".join(chunks).replace(" ", "").replace("\n", ""),
            text.replace(" ", "").replace("\n", ""),
        )

    def test_split_short_message_is_unchanged(self) -> None:
        self.assertEqual(_split_message("bonjour"), ["bonjour"])

    def test_permission_names_keeps_only_enabled(self) -> None:
        permissions = discord.Permissions(administrator=True, manage_messages=True)
        names = _permission_names(permissions)
        self.assertIn("administrator", names)
        self.assertIn("manage_messages", names)
        self.assertNotIn("ban_members", names)


class TestAdminPrompt(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = OpenRouterProvider(api_key="test", fallback=None)

    def test_admin_prompt_includes_privileged_context(self) -> None:
        messages = self.provider._build_messages(
            "quels sont les salons privés ?",
            [],
            {
                "task": "admin",
                "guild_name": "Mon Serveur",
                "channels": [{"name": "secret", "type": "text"}],
                "admin_permissions": ["administrator"],
            },
        )
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("administrateur", messages[0]["content"])
        self.assertIn("Mon Serveur", messages[0]["content"])
        self.assertIn("secret", messages[0]["content"])
        self.assertEqual(messages[-1], {"role": "user", "content": "quels sont les salons privés ?"})

    def test_admin_prompt_keeps_recent_history(self) -> None:
        history = [
            {"role": "user", "content": f"message {i}"}
            for i in range(20)
        ]
        messages = self.provider._build_messages("dernier", history, {"task": "admin"})
        # Prompt système + 16 tours max + message courant
        self.assertEqual(len(messages), 1 + 16 + 1)
        self.assertEqual(messages[-2]["content"], "message 19")

    def test_regular_prompt_is_unchanged(self) -> None:
        messages = self.provider._build_messages("bonjour", [], {})
        self.assertNotIn("assistant IA privé", messages[0]["content"])


if __name__ == "__main__":
    unittest.main()
