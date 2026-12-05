"""Tests du gestionnaire de conversations."""
from __future__ import annotations

import asyncio
import unittest

from messaging.models import InboundMessage, MessageId, ConversationKind
from messaging.conversation import ConversationManager
from messaging.errors import ConversationLockedError


def make_msg(
    author_id: int = 1,
    guild_id: int = 100,
    channel_id: int = 200,
    kind: ConversationKind = ConversationKind.GUILD,
) -> InboundMessage:
    return InboundMessage(
        message_id=MessageId(snowflake=1, conversation_key=""),
        content="test",
        author_id=author_id,
        author_name="Test",
        guild_id=guild_id,
        channel_id=channel_id,
        conversation_kind=kind,
    )


class TestConversationManager(unittest.TestCase):
    def setUp(self) -> None:
        self.config: dict[tuple[int | None, str], str] = {}

        def provider(guild_id: int | None, key: str):
            return self.config.get((guild_id, key))

        self.manager = ConversationManager(provider, ttl_seconds=60, max_history=5)

    def test_conversation_key_isolation_guild(self) -> None:
        msg1 = make_msg(channel_id=200)
        msg2 = make_msg(channel_id=300)
        self.assertNotEqual(msg1.conversation_key, msg2.conversation_key)

    def test_conversation_key_isolation_user(self) -> None:
        """Dans un salon, la conversation est partagée (clé par canal).
        L'isolation se fait entre canaux différents."""
        msg1 = make_msg(author_id=1, channel_id=200)
        msg2 = make_msg(author_id=2, channel_id=300)
        self.assertNotEqual(msg1.conversation_key, msg2.conversation_key)

    def test_dm_key_contains_user(self) -> None:
        msg = make_msg(author_id=42, kind=ConversationKind.DM, guild_id=None)
        self.assertEqual(msg.conversation_key, "dm:42")

    def test_support_key_contains_guild_and_user(self) -> None:
        msg = make_msg(author_id=42, guild_id=100, kind=ConversationKind.SUPPORT)
        self.assertEqual(msg.conversation_key, "support:100:42")

    def test_acquire_creates_conversation(self) -> None:
        async def run() -> None:
            msg = make_msg()
            conv = await self.manager.acquire(msg)
            self.assertIsNotNone(conv)
            self.assertEqual(conv.author_id, 1)
            await self.manager.release(msg.conversation_key)

        asyncio.run(run())

    def test_locked_conversation_raises(self) -> None:
        async def run() -> None:
            msg = make_msg()
            conv = await self.manager.acquire(msg)
            # Simule un verrou déjà pris
            lock = self.manager._lock_for(msg.conversation_key)
            await lock.acquire()
            try:
                with self.assertRaises(ConversationLockedError):
                    await self.manager.acquire(msg)
            finally:
                lock.release()
            await self.manager.release(msg.conversation_key)

        asyncio.run(run())

    def test_add_turn_bounded_history(self) -> None:
        async def run() -> None:
            msg = make_msg()
            conv = await self.manager.acquire(msg)
            for i in range(10):
                self.manager.add_turn(msg.conversation_key, "user", f"msg {i}")
            self.assertEqual(len(conv.history), 5)  # max_history=5
            self.assertEqual(conv.history[-1]["content"], "msg 9")
            await self.manager.release(msg.conversation_key)

        asyncio.run(run())

    def test_cleanup_expired(self) -> None:
        async def run() -> None:
            msg = make_msg()
            conv = await self.manager.acquire(msg)
            # Force l'expiration
            conv.last_activity = 0
            removed = self.manager.cleanup_expired()
            self.assertEqual(removed, 1)
            self.assertIsNone(self.manager.get(msg.conversation_key))
            await self.manager.release(msg.conversation_key)

        asyncio.run(run())

    def test_delete_user_data(self) -> None:
        async def run() -> None:
            msg = make_msg(author_id=42, kind=ConversationKind.DM, guild_id=None)
            await self.manager.acquire(msg)
            removed = self.manager.delete_user_data(42)
            self.assertEqual(removed, 1)
            await self.manager.release(msg.conversation_key)

        asyncio.run(run())

    def test_reset_conversation(self) -> None:
        async def run() -> None:
            msg = make_msg()
            await self.manager.acquire(msg)
            self.manager.add_turn(msg.conversation_key, "user", "hello")
            self.assertTrue(self.manager.reset_conversation(msg.conversation_key))
            new_conv = self.manager.get(msg.conversation_key)
            self.assertIsNotNone(new_conv)
            self.assertEqual(len(new_conv.history), 0)
            await self.manager.release(msg.conversation_key)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
