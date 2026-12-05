"""Tests du gestionnaire de mémoire."""
from __future__ import annotations

import asyncio
import unittest

from messaging.models import Conversation, ConversationKind
from messaging.memory import MemoryManager


class FakeStore:
    """Double de test pour le stockage persistant."""

    def __init__(self) -> None:
        self.turns: list[dict] = []
        self.deleted = 0

    def save_turn(self, key: str, kind: str, user_id: int, role: str, content: str) -> None:
        self.turns.append({"key": key, "kind": kind, "user_id": user_id, "role": role, "content": content})

    def get_turns(self, key: str, limit: int = 10) -> list[dict]:
        return [t for t in self.turns if t["key"] == key][-limit:]

    def delete_user_turns(self, user_id: int) -> int:
        count = len([t for t in self.turns if t["user_id"] == user_id])
        self.turns = [t for t in self.turns if t["user_id"] != user_id]
        self.deleted += count
        return count


class TestMemoryManager(unittest.TestCase):
    def setUp(self) -> None:
        self.config: dict[tuple[int | None, str], str] = {}

        def provider(*args):
            guild_id = args[0] if len(args) > 0 else None
            key = args[1] if len(args) > 1 else ""
            default = args[2] if len(args) > 2 else None
            return self.config.get((guild_id, key), default)

        self.store = FakeStore()
        self.memory = MemoryManager(provider, persistent_store=self.store)

    def _make_conv(self, key: str = "guild:100:200", user_id: int = 1) -> Conversation:
        return Conversation(
            key=key,
            kind=ConversationKind.GUILD,
            author_id=user_id,
            guild_id=100,
            channel_id=200,
        )

    def test_add_turn_session_only(self) -> None:
        conv = self._make_conv()
        self.memory.add_turn(conv, "user", "Bonjour")
        self.memory.add_turn(conv, "assistant", "Bonjour !")
        context = self.memory.get_context(conv)
        self.assertEqual(len(context), 2)

    def test_add_turn_persistent_when_enabled(self) -> None:
        self.config[(100, "memory_persistent")] = "true"
        conv = self._make_conv()
        self.memory.add_turn(conv, "user", "Bonjour")
        self.assertEqual(len(self.store.turns), 1)
        self.assertEqual(self.store.turns[0]["content"], "Bonjour")

    def test_no_persistent_when_disabled(self) -> None:
        conv = self._make_conv()
        self.memory.add_turn(conv, "user", "Bonjour")
        self.assertEqual(len(self.store.turns), 0)

    def test_context_bounded(self) -> None:
        conv = self._make_conv()
        for i in range(30):
            self.memory.add_turn(conv, "user", f"msg {i}")
        context = self.memory.get_context(conv, max_turns=10)
        self.assertLessEqual(len(context), 10)

    def test_clear_session(self) -> None:
        conv = self._make_conv()
        self.memory.add_turn(conv, "user", "Bonjour")
        self.assertTrue(self.memory.clear_session(conv.key))
        self.assertFalse(self.memory.clear_session(conv.key))

    def test_delete_user_data(self) -> None:
        conv = self._make_conv(user_id=42)
        self.memory.add_turn(conv, "user", "Bonjour")
        self.store.turns.append({"key": "x", "kind": "guild", "user_id": 42, "role": "user", "content": "test"})
        result = self.memory.delete_user_data(42, guild_id=100)
        self.assertGreaterEqual(result["sessions"], 0)
        self.assertGreaterEqual(result["persistent"], 1)

    def test_preferences(self) -> None:
        self.memory.set_preference(1, "lang", "fr")
        self.assertEqual(self.memory.get_preference(1, "lang"), "fr")
        self.assertEqual(self.memory.get_preference(2, "lang", "en"), "en")

    def test_isolation_between_users(self) -> None:
        conv1 = self._make_conv(key="dm:1", user_id=1)
        conv2 = self._make_conv(key="dm:2", user_id=2)
        self.memory.add_turn(conv1, "user", "secret user 1")
        self.memory.add_turn(conv2, "user", "secret user 2")
        ctx1 = self.memory.get_context(conv1)
        ctx2 = self.memory.get_context(conv2)
        self.assertTrue(all("user 1" in t["content"] for t in ctx1))
        self.assertTrue(all("user 2" in t["content"] for t in ctx2))


if __name__ == "__main__":
    unittest.main()
