"""Tests du pipeline de traitement."""
from __future__ import annotations

import asyncio
import unittest

from messaging.models import InboundMessage, MessageId, ConversationKind, RouteAction
from messaging.pipeline import MessagePipeline, RateLimiter
from messaging.router import MessageRouter
from messaging.conversation import ConversationManager
from messaging.memory import MemoryManager
from messaging.providers import ProviderManager, LocalRuleProvider


def make_msg(
    content: str = "Bonjour",
    author_id: int = 1,
    guild_id: int | None = 100,
    channel_id: int = 200,
    is_bot: bool = False,
    is_mention: bool = False,
    kind: ConversationKind = ConversationKind.GUILD,
    metadata: dict | None = None,
) -> InboundMessage:
    return InboundMessage(
        message_id=MessageId(snowflake=1, conversation_key=""),
        content=content,
        author_id=author_id,
        author_name="Test",
        guild_id=guild_id,
        channel_id=channel_id,
        conversation_kind=kind,
        is_bot=is_bot,
        is_mention=is_mention,
        metadata=metadata or {},
    )


class TestRateLimiter(unittest.TestCase):
    def test_allows_under_limit(self) -> None:
        rl = RateLimiter(max_calls=3, window_seconds=60)
        self.assertTrue(rl.check(1))
        self.assertTrue(rl.check(1))
        self.assertTrue(rl.check(1))

    def test_blocks_over_limit(self) -> None:
        rl = RateLimiter(max_calls=2, window_seconds=60)
        rl.check(1)
        rl.check(1)
        self.assertFalse(rl.check(1))

    def test_isolated_per_user(self) -> None:
        rl = RateLimiter(max_calls=1, window_seconds=60)
        self.assertTrue(rl.check(1))
        self.assertTrue(rl.check(2))

    def test_reset(self) -> None:
        rl = RateLimiter(max_calls=1, window_seconds=60)
        rl.check(1)
        self.assertFalse(rl.check(1))
        rl.reset(1)
        self.assertTrue(rl.check(1))


class TestPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.config: dict[tuple[int | None, str], str] = {}

        def provider(*args):
            guild_id = args[0] if len(args) > 0 else None
            key = args[1] if len(args) > 1 else ""
            default = args[2] if len(args) > 2 else None
            return self.config.get((guild_id, key), default)

        router = MessageRouter(provider)
        conversations = ConversationManager(provider)
        memory = MemoryManager(provider)
        providers = ProviderManager(LocalRuleProvider())
        self.pipeline = MessagePipeline(router, conversations, memory, providers)

    def test_detects_french_summary_requests(self) -> None:
        from messaging.pipeline import is_summary_request

        self.assertTrue(is_summary_request("Fais un résumé des messages de #général"))
        self.assertTrue(is_summary_request("Peux-tu résumer ce salon ?"))
        self.assertFalse(is_summary_request("Quels salons existe-t-il sur le serveur ?"))

    def test_bot_message_ignored(self) -> None:
        async def run() -> None:
            msg = make_msg(is_bot=True)
            result = await self.pipeline.process(msg)
            self.assertFalse(result.success)
            self.assertEqual(result.error, "ignored:bot_message")

        asyncio.run(run())

    def test_server_channel_question_abstains_without_inventory(self) -> None:
        async def run() -> None:
            msg = make_msg(
                content="Quels salons sont sur ce serveur Discord ?",
                is_mention=True,
            )
            result = await self.pipeline.process(msg)
            self.assertTrue(result.success)
            self.assertIn("ne peux pas consulter", result.response or "")

        asyncio.run(run())

    def test_dm_produces_response(self) -> None:
        async def run() -> None:
            msg = make_msg(content="Bonjour", kind=ConversationKind.DM, guild_id=None)
            result = await self.pipeline.process(msg)
            self.assertTrue(result.success)
            self.assertIsNotNone(result.response)
            self.assertGreater(result.processing_time_ms, 0)

        asyncio.run(run())

    def test_server_channel_question_uses_actual_channel_inventory(self) -> None:
        async def run() -> None:
            msg = make_msg(
                content="Quelle salon était sur ce serveur Discord ?",
                is_mention=True,
                metadata={
                    "available_channels": [
                        {"name": "general", "type": "text", "category": "Communauté"},
                        {"name": "annonces", "type": "text", "category": "Informations"},
                    ]
                },
            )
            result = await self.pipeline.process(msg)
            self.assertTrue(result.success)
            self.assertIn("#general", result.response or "")
            self.assertIn("#annonces", result.response or "")

        asyncio.run(run())

    def test_rate_limit_blocks(self) -> None:
        async def run() -> None:
            self.pipeline._rate_limiter = RateLimiter(max_calls=1, window_seconds=60)
            msg = make_msg(is_mention=True)
            r1 = await self.pipeline.process(msg)
            r2 = await self.pipeline.process(msg)
            self.assertTrue(r1.success)
            self.assertFalse(r2.success)
            self.assertEqual(r2.error, "rate_limited")

        asyncio.run(run())

    def test_response_length_capped(self) -> None:
        async def run() -> None:
            msg = make_msg(is_mention=True)
            self.pipeline._max_response_length = 50
            result = await self.pipeline.process(msg)
            if result.success:
                self.assertLessEqual(len(result.response or ""), 50)

        asyncio.run(run())

    def test_conversation_memory_updated(self) -> None:
        async def run() -> None:
            msg = make_msg(content="Bonjour", is_mention=True)
            result = await self.pipeline.process(msg)
            if result.success:
                conv = self.pipeline._conversations.get(msg.conversation_key)
                self.assertIsNotNone(conv)
                self.assertEqual(len(conv.history), 2)  # user + assistant

        asyncio.run(run())

    def test_no_route_no_processing(self) -> None:
        async def run() -> None:
            msg = make_msg(content="Message quelconque")
            result = await self.pipeline.process(msg)
            self.assertFalse(result.success)
            self.assertIn("ignored", result.error or "")

        asyncio.run(run())


class TestLocalRuleProvider(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = LocalRuleProvider()

    def test_greeting(self) -> None:
        async def run() -> None:
            response = await self.provider.generate_response("Bonjour", [], {})
            self.assertIsNotNone(response)
            self.assertTrue(len(response) > 0)

        asyncio.run(run())

    def test_thanks(self) -> None:
        async def run() -> None:
            response = await self.provider.generate_response("merci", [], {})
            self.assertIsNotNone(response)

        asyncio.run(run())

    def test_help(self) -> None:
        async def run() -> None:
            response = await self.provider.generate_response("help", [], {})
            self.assertIsNotNone(response)
            self.assertIn("/help", response)

        asyncio.run(run())

    def test_fallback(self) -> None:
        async def run() -> None:
            response = await self.provider.generate_response("xqzjkw", [], {})
            self.assertIsNotNone(response)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
