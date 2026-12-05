from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

# Le module principal lit le token au import ; un jeton factice suffit aux tests.
os.environ.setdefault("DISCORD_TOKEN", "test-token")

import emergency
from main import MultifunctionBot
from webserver import WebServer

EXACT_MESSAGE = (
    "le bot a u un petit proleme ou a du etre arreter en urgence "
    "code d'ereur 2713873189 donne le a un admin du bot "
    "pour plus d'information est si tes pressé de m'utiliser ba chéééééééé"
)


class TestEmergencyModule(unittest.TestCase):
    def tearDown(self) -> None:
        emergency.set_emergency(False)

    def test_message_is_the_exact_requested_wording(self) -> None:
        self.assertEqual(emergency.emergency_message(), EXACT_MESSAGE)
        self.assertIn("2713873189", EXACT_MESSAGE)

    def test_toggle(self) -> None:
        self.assertFalse(emergency.is_emergency())
        self.assertTrue(emergency.set_emergency(True))
        self.assertTrue(emergency.is_emergency())
        self.assertFalse(emergency.set_emergency(False))
        self.assertFalse(emergency.is_emergency())

    def test_proactive_messages_follow_emergency_state(self) -> None:
        self.assertTrue(emergency.proactive_allowed())
        emergency.set_emergency(True)
        self.assertFalse(emergency.proactive_allowed())
        emergency.set_emergency(False)
        self.assertTrue(emergency.proactive_allowed())


class TestEmergencyWebServer(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        emergency.set_emergency(False)
        self.server = WebServer(SimpleNamespace())

    def tearDown(self) -> None:
        emergency.set_emergency(False)

    async def test_read_is_public(self) -> None:
        request = SimpleNamespace(method="GET", json=AsyncMock())

        response = await self.server._handle_mini_admin(request)

        payload = json.loads(response.text)
        self.assertEqual(response.status, 200)
        self.assertFalse(payload["active"])
        self.assertEqual(payload["code"], "2713873189")

    async def test_write_requires_password(self) -> None:
        request = SimpleNamespace(
            method="POST",
            json=AsyncMock(return_value={"password": "mauvais", "active": True}),
        )

        response = await self.server._handle_mini_admin(request)

        self.assertEqual(response.status, 403)
        self.assertFalse(emergency.is_emergency())

    async def test_write_with_password_changes_real_state(self) -> None:
        request = SimpleNamespace(
            method="POST",
            json=AsyncMock(return_value={"password": emergency.EMERGENCY_PASSWORD, "active": True}),
        )

        response = await self.server._handle_mini_admin(request)

        self.assertEqual(response.status, 200)
        self.assertTrue(json.loads(response.text)["active"])
        self.assertTrue(emergency.is_emergency())


class TestEmergencyCommandGuards(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        emergency.set_emergency(True)

    def tearDown(self) -> None:
        emergency.set_emergency(False)

    async def test_slash_command_is_blocked_with_exact_message(self) -> None:
        send_message = AsyncMock()
        interaction = SimpleNamespace(
            response=SimpleNamespace(is_done=lambda: False, send_message=send_message),
            followup=SimpleNamespace(send=AsyncMock()),
        )

        allowed = await MultifunctionBot._emergency_interaction_check(
            SimpleNamespace(), interaction
        )

        self.assertFalse(allowed)
        send_message.assert_awaited_once_with(EXACT_MESSAGE, ephemeral=True)

    async def test_prefix_command_is_blocked_with_exact_message(self) -> None:
        send = AsyncMock()
        context = SimpleNamespace(send=send)

        allowed = await MultifunctionBot._emergency_command_check(
            SimpleNamespace(), context
        )

        self.assertFalse(allowed)
        send.assert_awaited_once_with(EXACT_MESSAGE)

    async def test_commands_run_normally_when_inactive(self) -> None:
        emergency.set_emergency(False)
        send_message = AsyncMock()
        interaction = SimpleNamespace(
            response=SimpleNamespace(is_done=lambda: False, send_message=send_message),
            followup=SimpleNamespace(send=AsyncMock()),
        )

        allowed = await MultifunctionBot._emergency_interaction_check(
            SimpleNamespace(), interaction
        )

        self.assertTrue(allowed)
        send_message.assert_not_awaited()
