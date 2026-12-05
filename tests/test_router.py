"""Tests du routeur de messages."""
from __future__ import annotations

import unittest

from messaging.models import InboundMessage, MessageId, ConversationKind, RouteAction
from messaging.router import MessageRouter


def make_msg(
    content: str = "Bonjour",
    author_id: int = 1,
    guild_id: int | None = 100,
    channel_id: int = 200,
    is_bot: bool = False,
    is_mention: bool = False,
    is_reply_to_bot: bool = False,
    kind: ConversationKind = ConversationKind.GUILD,
    metadata: dict | None = None,
) -> InboundMessage:
    return InboundMessage(
        message_id=MessageId(snowflake=12345, conversation_key=""),
        content=content,
        author_id=author_id,
        author_name="Test",
        guild_id=guild_id,
        channel_id=channel_id,
        conversation_kind=kind,
        is_bot=is_bot,
        is_mention=is_mention,
        is_reply_to_bot=is_reply_to_bot,
        metadata=metadata or {},
    )


class TestRouter(unittest.TestCase):
    def setUp(self) -> None:
        self.config: dict[tuple[int | None, str], str] = {}

        def provider(*args):
            guild_id = args[0] if len(args) > 0 else None
            key = args[1] if len(args) > 1 else ""
            default = args[2] if len(args) > 2 else None
            return self.config.get((guild_id, key), default)

        self.router = MessageRouter(provider)

    def test_bot_message_ignored(self) -> None:
        msg = make_msg(is_bot=True)
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.IGNORE)
        self.assertFalse(decision.should_process)

    def test_empty_message_ignored(self) -> None:
        msg = make_msg(content="")
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.IGNORE)

    def test_dm_auto_reply(self) -> None:
        msg = make_msg(kind=ConversationKind.DM, guild_id=None)
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.AUTO_REPLY)
        self.assertTrue(decision.should_process)

    def test_dm_disabled(self) -> None:
        self.config[(100, "dm_enabled")] = "false"
        msg = make_msg(kind=ConversationKind.DM, guild_id=100)
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.IGNORE)

    def test_mention_always_reply(self) -> None:
        msg = make_msg(is_mention=True)
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.ALWAYS_REPLY)
        self.assertTrue(decision.should_process)

    def test_reply_to_bot(self) -> None:
        msg = make_msg(is_reply_to_bot=True)
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.ALWAYS_REPLY)

    def test_allowed_channel(self) -> None:
        self.config[(100, "auto_reply_channels")] = "200,300"
        msg = make_msg(channel_id=200)
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.AUTO_REPLY)

    def test_disallowed_channel_ignored(self) -> None:
        self.config[(100, "auto_reply_channels")] = "300"
        msg = make_msg(channel_id=200)
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.IGNORE)

    def test_legacy_ai_channel(self) -> None:
        self.config[(100, "ai_channel")] = "200"
        decision = self.router.route(make_msg(channel_id=200))
        self.assertEqual(decision.action, RouteAction.AUTO_REPLY)
        self.assertEqual(decision.reason, "ai_channel")

    def test_allowed_role(self) -> None:
        msg = make_msg(metadata={"allowed_role_ids": {10, 20}, "author_role_ids": {20}})
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.AUTO_REPLY)

    def test_auto_reply_default_disabled(self) -> None:
        msg = make_msg()
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.IGNORE)

    def test_auto_reply_default_enabled(self) -> None:
        self.config[(100, "auto_reply_enabled")] = "true"
        msg = make_msg()
        decision = self.router.route(msg)
        self.assertEqual(decision.action, RouteAction.AUTO_REPLY)

    def test_deterministic_routing(self) -> None:
        """Les mêmes paramètres produisent la même décision."""
        msg = make_msg(is_mention=True)
        d1 = self.router.route(msg)
        d2 = self.router.route(msg)
        self.assertEqual(d1.action, d2.action)
        self.assertEqual(d1.reason, d2.reason)


if __name__ == "__main__":
    unittest.main()
