from __future__ import annotations

import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord
from aiohttp import web

from webserver import (
    CONFIG_FIELDS,
    CSRF_COOKIE,
    WebServer,
    _mini_room_name,
    _mini_room_text,
)


class TestWebServerSend(unittest.IsolatedAsyncioTestCase):
    async def test_unauthenticated_panel_does_not_expose_api_key(self):
        bot = SimpleNamespace(is_ready=lambda: False, guilds=[], latency=0, user=None)
        server = WebServer(bot)

        response = await server._handle_index(None)

        self.assertIn("/auth/login", response.text)
        self.assertNotIn("Clé API", response.text)

    async def test_guild_and_channel_ids_are_json_strings(self):
        guild_id = 123456789012345678
        channel_id = 987654321098765432
        channel = SimpleNamespace(
            id=channel_id,
            name="general",
            permissions_for=lambda _member: SimpleNamespace(view_channel=True, send_messages=True),
        )
        guild = SimpleNamespace(
            id=guild_id,
            name="Test server",
            member_count=1,
            me=object(),
            text_channels=[channel],
        )
        server = WebServer(SimpleNamespace(guilds=[guild]))

        response = await server._handle_guilds(None)
        payload = json.loads(response.text)

        self.assertEqual(payload["guilds"][0]["id"], str(guild_id))
        self.assertEqual(payload["guilds"][0]["channels"][0]["id"], str(channel_id))

    async def test_panel_submission_keeps_snowflake_ids_as_strings(self):
        bot = SimpleNamespace(is_ready=lambda: False, guilds=[], latency=0, user=None)
        server = WebServer(bot)
        server._sessions["test-session"] = {
            "username": "Test user",
            "csrf": "test-csrf-token",
            "expires_at": time.time() + 60,
            "guild_permissions": {},
            "user_id": "1",
        }
        request = SimpleNamespace(cookies={"dashboard_session": "test-session"})

        response = await server._handle_index(request)

        self.assertIn("guild_id: guildId, channel_id: channelId", response.text)
        self.assertNotIn("parseInt(guildId)", response.text)
        self.assertNotIn("parseInt(channelId)", response.text)
        self.assertNotIn("API_KEY", response.text)

    async def test_api_requires_discord_session(self):
        server = WebServer(SimpleNamespace())
        request = SimpleNamespace(
            path="/api/guilds",
            method="GET",
            cookies={},
            headers={},
        )

        response = await server._auth_middleware(request, AsyncMock())

        self.assertEqual(response.status, 401)

    async def test_user_without_manage_messages_cannot_use_moderation_api(self):
        server = WebServer(SimpleNamespace())
        session = {"user_id": "7", "guild_permissions": {"123": discord.Permissions(view_channel=True).value}}
        request = SimpleNamespace(
            json=AsyncMock(return_value={"guild_id": "123", "action": "clear", "channel_id": "456"}),
            get=lambda key: session if key == "panel_session" else None,
        )

        response = await server._handle_action(request)

        self.assertEqual(response.status, 403)
        self.assertIn("permission", json.loads(response.text)["error"].lower())

    async def test_panel_bump_records_the_authenticated_member(self):
        actor = SimpleNamespace(id=7, display_name="Bumper")
        channel = Mock(spec=discord.TextChannel)
        channel.send = AsyncMock()
        bump_data = {"last_bump": 0, "bump_count": 1, "channel_id": 456, "invite_url": "", "description": ""}
        guild = SimpleNamespace(
            id=123,
            name="Server",
            me=object(),
            icon=None,
            get_member=lambda user_id: actor,
            get_channel=lambda channel_id: channel if channel_id == 456 else None,
        )
        db = SimpleNamespace(
            get_bump_data=lambda guild_id: bump_data,
            get_config=lambda guild_id, key, default=None: 60,
            record_bump=Mock(return_value=(2, 1000)),
        )
        bot = SimpleNamespace(get_guild=lambda guild_id: guild, db=db, get_cog=lambda name: None)
        server = WebServer(bot)
        session = {"user_id": "7", "guild_permissions": {"123": 0}}
        request = SimpleNamespace(
            json=AsyncMock(return_value={"guild_id": "123", "action": "bump"}),
            get=lambda key: session if key == "panel_session" else None,
        )

        response = await server._handle_action(request)

        self.assertEqual(response.status, 200)
        db.record_bump.assert_called_once_with(123, 7)
        channel.send.assert_awaited_once()

    async def test_clear_action_requires_explicit_confirmation(self):
        permissions = discord.Permissions(manage_messages=True, view_channel=True)
        actor = SimpleNamespace(id=7, guild_permissions=permissions)
        bot_member = SimpleNamespace(id=8)
        channel = Mock(spec=discord.TextChannel)
        channel.id = 456
        channel.guild = SimpleNamespace(id=123)
        channel.permissions_for.return_value = permissions
        channel.purge = AsyncMock(return_value=[object()])
        guild = SimpleNamespace(
            id=123,
            owner_id=99,
            me=bot_member,
            get_member=lambda user_id: actor if user_id == 7 else None,
            get_channel=lambda channel_id: channel if channel_id == 456 else None,
        )
        session = {
            "user_id": "7",
            "guild_permissions": {"123": discord.Permissions(manage_messages=True).value},
        }
        server = WebServer(SimpleNamespace(get_guild=lambda guild_id: guild))
        request = SimpleNamespace(
            json=AsyncMock(return_value={
                "guild_id": "123",
                "action": "clear",
                "channel_id": "456",
                "amount": 10,
                "confirmed": False,
            }),
            get=lambda key: session if key == "panel_session" else None,
        )

        response = await server._handle_action(request)

        self.assertEqual(response.status, 400)
        channel.purge.assert_not_awaited()

    async def test_configuration_change_requires_administrator(self):
        permissions = discord.Permissions(manage_guild=True)
        request = SimpleNamespace(
            json=AsyncMock(return_value={
                "guild_id": "123",
                "action": "set_config",
                "key": "xp_enabled",
                "value": "false",
            }),
            get=lambda key: {
                "user_id": "7",
                "guild_permissions": {"123": permissions.value},
            } if key == "panel_session" else None,
        )
        server = WebServer(SimpleNamespace())

        response = await server._handle_action(request)

        self.assertEqual(response.status, 403)
        self.assertIn("administrator", json.loads(response.text)["error"].lower())

    async def test_administrator_can_save_whitelisted_setting(self):
        permissions = discord.Permissions(administrator=True)
        actor = SimpleNamespace(id=7, guild_permissions=permissions)
        guild = SimpleNamespace(
            id=123,
            get_member=lambda user_id: actor,
        )
        db = SimpleNamespace(set_config_immediate=Mock())
        session = {"user_id": "7", "guild_permissions": {"123": permissions.value}}
        request = SimpleNamespace(
            json=AsyncMock(return_value={
                "guild_id": "123",
                "action": "set_config",
                "key": "xp_enabled",
                "value": "false",
            }),
            get=lambda key: session if key == "panel_session" else None,
        )
        server = WebServer(SimpleNamespace(get_guild=lambda guild_id: guild, db=db))

        response = await server._handle_action(request)

        self.assertEqual(response.status, 200)
        db.set_config_immediate.assert_called_once_with(123, "xp_enabled", "false")

    async def test_guild_list_hides_channels_the_member_cannot_view(self):
        member = SimpleNamespace(id=7)
        bot_member = SimpleNamespace(id=8)
        public_channel = SimpleNamespace(
            id=10,
            name="general",
            permissions_for=lambda target: SimpleNamespace(
                view_channel=True,
                send_messages=True,
            ),
        )
        private_channel = SimpleNamespace(
            id=11,
            name="staff",
            permissions_for=lambda target: SimpleNamespace(
                view_channel=target.id == bot_member.id,
                send_messages=True,
            ),
        )
        guild = SimpleNamespace(
            id=123,
            name="Server",
            member_count=2,
            me=bot_member,
            text_channels=[public_channel, private_channel],
            get_member=lambda user_id: member if user_id == member.id else None,
        )
        server = WebServer(SimpleNamespace(guilds=[guild]))
        request = {
            "panel_session": {
                "user_id": "7",
                "guild_permissions": {"123": 0},
            }
        }

        response = await server._handle_guilds(request)

        payload = json.loads(response.text)
        self.assertEqual([channel["name"] for channel in payload["guilds"][0]["channels"]], ["general"])

    async def test_dashboard_hides_admin_data_from_regular_members(self):
        member = SimpleNamespace(
            id=7,
            display_name="Member",
            guild_permissions=discord.Permissions(view_channel=True),
        )
        guild = SimpleNamespace(
            id=123,
            name="Server",
            member_count=1,
            me=SimpleNamespace(id=8),
            members=[member],
            roles=[],
            text_channels=[],
            get_member=lambda user_id: member if user_id == 7 else None,
        )
        db = SimpleNamespace(
            leaderboard=lambda guild_id, limit: [],
            get_bumpers_leaderboard=lambda guild_id, limit: [],
            get_active_quests=lambda guild_id, user_id: [],
            get_meme_templates=lambda guild_id: [],
            get_total_xp=lambda guild_id, user_id: 0,
            get_level=lambda guild_id, user_id: 0,
            get_badges=lambda guild_id, user_id: [],
        )
        bot = SimpleNamespace(get_guild=lambda guild_id: guild, db=db)
        server = WebServer(bot)
        request = SimpleNamespace(
            query={"guild_id": "123"},
            get=lambda key: {"user_id": "7", "guild_permissions": {"123": 0}}
            if key == "panel_session" else None,
        )

        response = await server._handle_dashboard_data(request)

        payload = json.loads(response.text)
        self.assertEqual(response.status, 200)
        self.assertIn("my_quests", payload)
        self.assertNotIn("roles", payload)
        self.assertNotIn("pending_quests", payload)
        self.assertNotIn("configuration", payload)

    async def test_warning_api_limits_access_to_self_or_moderators(self):
        db = SimpleNamespace(get_warnings=Mock(return_value=[]))
        server = WebServer(SimpleNamespace(get_guild=lambda guild_id: object(), db=db))
        session = {"user_id": "7", "guild_permissions": {"123": discord.Permissions(view_channel=True).value}}
        request = SimpleNamespace(
            query={"guild_id": "123", "member_id": "8"},
            get=lambda key: session if key == "panel_session" else None,
        )

        response = await server._handle_warnings(request)

        self.assertEqual(response.status, 403)
        db.get_warnings.assert_not_called()

    async def test_dashboard_only_exposes_whitelisted_configuration(self):
        member = SimpleNamespace(
            id=7,
            display_name="Admin",
            guild_permissions=discord.Permissions(administrator=True),
        )
        guild = SimpleNamespace(
            id=123,
            name="Server",
            member_count=1,
            me=SimpleNamespace(id=8),
            members=[member],
            roles=[],
            text_channels=[],
            get_member=lambda user_id: member,
        )
        db = SimpleNamespace(
            leaderboard=lambda guild_id, limit: [],
            get_bumpers_leaderboard=lambda guild_id, limit: [],
            get_active_quests=lambda guild_id, user_id: [],
            get_pending_quests=lambda guild_id: [],
            get_meme_templates=lambda guild_id: [],
            get_total_xp=lambda guild_id, user_id: 0,
            get_level=lambda guild_id, user_id: 0,
            get_badges=lambda guild_id, user_id: [],
            flush=Mock(),
            get_config=lambda guild_id, key, default=None: None,
            _config_cache={(123, "ai_channel"): "10", (123, "private_value"): "secret"},
        )
        server = WebServer(SimpleNamespace(get_guild=lambda guild_id: guild, db=db))
        request = SimpleNamespace(
            query={"guild_id": "123"},
            get=lambda key: {"user_id": "7", "guild_permissions": {"123": discord.Permissions(administrator=True).value}}
            if key == "panel_session" else None,
        )

        response = await server._handle_dashboard_data(request)
        configuration = json.loads(response.text)["configuration"]

        self.assertEqual(configuration, {"ai_channel": "10"})

    async def test_state_changing_api_requires_valid_csrf_token(self):
        server = WebServer(SimpleNamespace())
        session = {"csrf": "known-token", "expires_at": time.time() + 60}
        server._sessions["session-id"] = session

        class Request(SimpleNamespace):
            def __setitem__(self, key, value):
                setattr(self, key, value)

        request = Request(
            path="/api/send",
            method="POST",
            cookies={"dashboard_session": "session-id"},
            headers={"X-Panel-CSRF": "wrong-token"},
        )

        response = await server._auth_middleware(request, AsyncMock())

        self.assertEqual(response.status, 403)

    async def test_csrf_cookie_allows_an_already_open_tab_after_restart(self):
        server = WebServer(SimpleNamespace())
        session = {"csrf": "new-session-token", "expires_at": time.time() + 60}
        server._sessions["session-id"] = session

        class Request(SimpleNamespace):
            def __setitem__(self, key, value):
                setattr(self, key, value)

        request = Request(
            path="/api/action",
            method="POST",
            cookies={"dashboard_session": "session-id", CSRF_COOKIE: "old-page-token"},
            headers={"X-Panel-CSRF": "old-page-token"},
        )
        handler = AsyncMock()
        response = await server._auth_middleware(request, handler)

        handler.assert_awaited_once_with(request)
        self.assertNotEqual(getattr(response, "status", 200), 403)

    async def test_global_broadcast_requires_configured_owner(self):
        server = WebServer(SimpleNamespace())
        request = SimpleNamespace(json=AsyncMock(return_value={"content": "Announcement"}), get=lambda _key: None)

        response = await server._handle_broadcast(request)

        self.assertEqual(response.status, 403)
        self.assertEqual(json.loads(response.text)["error"], "Only the configured bot owner can broadcast")

    async def test_fetches_selected_guild_channel_when_channel_cache_misses(self):
        channel = Mock(spec=discord.TextChannel)
        channel.send = AsyncMock()
        channel.permissions_for.return_value = SimpleNamespace(send_messages=True)
        guild = SimpleNamespace(
            id=123,
            me=object(),
            get_channel=lambda channel_id: None,
            fetch_channel=AsyncMock(return_value=channel),
        )
        channel.guild = guild
        bot = SimpleNamespace(get_guild=lambda guild_id: guild)
        server = WebServer(bot)
        request = SimpleNamespace(
            json=AsyncMock(return_value={"guild_id": 123, "channel_id": 456, "content": "Bonjour"})
        )

        response = await server._handle_send(request)

        self.assertEqual(response.status, 200)
        self.assertTrue(json.loads(response.text)["success"])
        guild.fetch_channel.assert_awaited_once_with(456)
        channel.send.assert_awaited_once()
        self.assertEqual(channel.send.await_args.args, ("Bonjour",))
        self.assertEqual(
            channel.send.await_args.kwargs["allowed_mentions"].to_dict(),
            discord.AllowedMentions.none().to_dict(),
        )

    async def test_rejects_channel_from_unselected_guild(self):
        bot = SimpleNamespace(get_guild=lambda guild_id: None)
        server = WebServer(bot)
        request = SimpleNamespace(
            json=AsyncMock(return_value={"guild_id": 123, "channel_id": 456, "content": "Bonjour"})
        )

        response = await server._handle_send(request)

        self.assertEqual(response.status, 404)
        self.assertEqual(json.loads(response.text)["error"], "Guild not found")


class TestWebServerGiveaways(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.row = {
            "id": 1,
            "guild_id": 123,
            "channel_id": 456,
            "message_id": 789,
            "prize": "Lot",
            "winners": 1,
            "end_at": 9999999999,
            "status": "active",
            "participants": "5,6",
            "winner_ids": "",
        }
        self.db = SimpleNamespace(
            get_giveaway=Mock(return_value=self.row),
            get_giveaway_by_id=Mock(return_value=self.row),
            get_giveaway_by_message=Mock(return_value=self.row),
            get_giveaway_participants=Mock(return_value=[5, 6]),
            update_giveaway=Mock(return_value=True),
            cancel_giveaway=Mock(return_value=True),
            remove_giveaway_participant=Mock(return_value=True),
            set_giveaway_winners=Mock(),
            add_audit_log=Mock(),
        )
        guild = SimpleNamespace(
            id=123,
            get_channel=lambda channel_id: None,
            get_member=lambda user_id: None,
        )
        self.bot = SimpleNamespace(
            get_guild=lambda guild_id: guild,
            get_cog=lambda name: None,
            db=self.db,
        )
        self.session = {
            "user_id": "7",
            "guild_permissions": {"123": discord.Permissions(manage_messages=True).value},
        }

    async def call_action(self, **payload):
        server = WebServer(self.bot)
        data = {"guild_id": "123", **payload}
        request = SimpleNamespace(
            json=AsyncMock(return_value=data),
            get=lambda key: self.session if key == "panel_session" else None,
        )
        return await server._handle_action(request)

    async def test_moderator_can_edit_giveaway(self):
        response = await self.call_action(
            action="giveaway_edit", giveaway_id="1", prize="Nouveau lot", winners="2"
        )

        self.assertEqual(response.status, 200)
        self.db.update_giveaway.assert_called_once_with(1, prize="Nouveau lot", winners=2)

    async def test_moderator_can_cancel_giveaway(self):
        response = await self.call_action(action="giveaway_cancel", giveaway_id="1")

        self.assertEqual(response.status, 200)
        self.db.cancel_giveaway.assert_called_once_with(1)

    async def test_reroll_rejects_active_giveaway(self):
        response = await self.call_action(action="giveaway_reroll", giveaway_id="1")

        self.assertEqual(response.status, 400)
        self.db.set_giveaway_winners.assert_not_called()


    async def test_moderator_can_remove_participant(self):
        response = await self.call_action(
            action="giveaway_remove_participant", giveaway_id="1", user_id="5"
        )

        self.assertEqual(response.status, 200)
        self.db.remove_giveaway_participant.assert_called_once_with(789, 5)

    async def test_regular_member_cannot_edit_giveaway(self):
        self.session = {"user_id": "7", "guild_permissions": {"123": 0}}
        response = await self.call_action(
            action="giveaway_edit", giveaway_id="1", prize="Triche"
        )

        self.assertEqual(response.status, 403)
        self.db.update_giveaway.assert_not_called()


class TestWebServerExternalAccess(unittest.IsolatedAsyncioTestCase):
    async def test_oauth_callback_is_handled_on_the_root_redirect_uri(self):
        server = WebServer(SimpleNamespace())
        callback = AsyncMock(return_value=web.Response(text="connexion"))
        server._handle_auth_callback = callback
        request = SimpleNamespace(query={"code": "abc", "state": "xyz"})

        response = await server._handle_index(request)

        self.assertEqual(response.text, "connexion")
        callback.assert_awaited_once_with(request)

    def test_proxy_requests_never_get_the_loopback_superuser_session(self):
        self.assertTrue(
            WebServer._is_loopback(SimpleNamespace(remote="127.0.0.1", headers={}))
        )
        self.assertFalse(
            WebServer._is_loopback(
                SimpleNamespace(
                    remote="127.0.0.1", headers={"X-Forwarded-For": "1.2.3.4"}
                )
            )
        )
        self.assertFalse(
            WebServer._is_loopback(
                SimpleNamespace(
                    remote="127.0.0.1", headers={"Cf-Connecting-Ip": "1.2.3.4"}
                )
            )
        )
        self.assertFalse(WebServer._is_loopback(SimpleNamespace(headers={})))


class TestWebServerMiniChat(unittest.IsolatedAsyncioTestCase):
    def make_request(self, payload):
        return SimpleNamespace(json=AsyncMock(return_value=payload), remote="198.51.100.7")

    async def test_empty_message_is_rejected(self):
        server = WebServer(SimpleNamespace())

        response = await server._handle_mini_chat(self.make_request({"message": "   "}))

        self.assertEqual(response.status, 400)

    async def test_reply_comes_from_ai_engine_without_secrets(self):
        server = WebServer(SimpleNamespace())
        engine = SimpleNamespace(
            generate=AsyncMock(return_value=SimpleNamespace(text="Salut, humain.", label="Groq"))
        )
        request = self.make_request({"message": "Bonjour", "history": []})

        with patch("cogs.ai_engine.AI_ENGINE", engine):
            response = await server._handle_mini_chat(request)

        payload = json.loads(response.text)
        self.assertEqual(response.status, 200)
        self.assertIn("Salut, humain.", payload["reply"])
        self.assertIn("Bellobot", payload["reply"])
        self.assertEqual(payload["backend"], "Groq")
        self.assertNotIn("TOKEN", response.text)
        self.assertNotIn("API_KEY", response.text)
        system_prompt = engine.generate.await_args.args[0][0]["content"]
        self.assertIn("Cocomu", system_prompt)

    async def test_second_immediate_message_is_throttled(self):
        server = WebServer(SimpleNamespace())
        engine = SimpleNamespace(
            generate=AsyncMock(return_value=SimpleNamespace(text="Réponse.", label="Groq"))
        )
        request = self.make_request({"message": "Salut", "history": []})

        with patch("cogs.ai_engine.AI_ENGINE", engine):
            first = await server._handle_mini_chat(request)
            second = await server._handle_mini_chat(request)

        self.assertEqual(first.status, 200)
        self.assertEqual(second.status, 429)
        self.assertEqual(engine.generate.await_count, 1)


class TestMiniRoom(unittest.IsolatedAsyncioTestCase):
    def test_names_and_texts_are_bounded(self):
        self.assertEqual(_mini_room_name("  Alice  ", 3), "Alice")
        self.assertEqual(_mini_room_name("   ", 7), "Invité 7")
        self.assertEqual(len(_mini_room_name("x" * 100, 1)), 24)
        self.assertEqual(_mini_room_text("  salut  \n\n  toi  "), "salut\ntoi")
        self.assertEqual(len(_mini_room_text("a" * 5000)), 2000)

    async def test_broadcast_reaches_humans_and_drops_dead_socket(self):
        server = WebServer(SimpleNamespace())
        alive = SimpleNamespace(send_json=AsyncMock())
        dead = SimpleNamespace(send_json=AsyncMock(side_effect=RuntimeError("parti")))
        server._room_clients = {"a": alive, "b": dead}
        server._room_names = {"a": "Alice", "b": "Bob"}

        await server._room_broadcast({"type": "message", "text": "salut"})

        alive.send_json.assert_awaited_once_with({"type": "message", "text": "salut"})
        self.assertEqual(server._room_clients, {"a": alive})
        self.assertEqual(server._room_names, {"a": "Alice"})


class TestHourlyRankingConfig(unittest.IsolatedAsyncioTestCase):
    async def test_dashboard_can_enable_the_ranking_and_choose_its_channel(self):
        self.assertIn("hourly_ranking_enabled", CONFIG_FIELDS)
        self.assertIn("hourly_ranking_channel_id", CONFIG_FIELDS)

        saved: dict[str, str] = {}
        server = WebServer(SimpleNamespace())
        server._set_config_value = lambda guild_id, key, value: saved.__setitem__(key, value)
        server._call_db = Mock()
        guild = SimpleNamespace(get_channel=lambda channel_id: object() if channel_id == 42 else None)

        result = await server._action_hourly_ranking_config(
            guild,
            1,
            7,
            {"enabled": "true", "channel_id": "42"},
            None,
        )

        self.assertEqual(result, {"enabled": True, "channel_id": "42"})
        self.assertEqual(saved, {
            "hourly_ranking_enabled": "true",
            "hourly_ranking_channel_id": "42",
        })


if __name__ == "__main__":
    unittest.main()
