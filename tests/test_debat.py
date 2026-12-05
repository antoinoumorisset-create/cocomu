"""Tests du mode débat entre deux IA."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from cogs.debat import (
    DebateCog,
    DebateSession,
    _GUEST_CHOICES,
    _MODEL_CHOICES,
    _STOP_RE,
)


class TestDebateStopDetection(unittest.TestCase):
    def test_french_and_english_stop_words(self) -> None:
        for text in (
            "stop",
            "STOP !",
            "arrêtez",
            "arrête le débat",
            "stoppez ça",
            "taisez-vous",
            "fin du débat",
            "terminé",
        ):
            self.assertIsNotNone(_STOP_RE.search(text), text)

    def test_normal_sentences_do_not_stop_the_debate(self) -> None:
        for text in (
            "salut, ça va ?",
            "c'est une belle discussion",
            "je suis enfin convaincu",
            "parle-moi de musique",
        ):
            self.assertIsNone(_STOP_RE.search(text), text)


class TestDebateAvailability(unittest.TestCase):
    def test_warns_when_a_chosen_backend_is_quarantined(self) -> None:
        rows = [
            {
                "backend": "gemini",
                "label": "Gemini",
                "configured": True,
                "blocked_for": 42,
            },
            {
                "backend": "mistral",
                "label": "Mistral",
                "configured": True,
                "blocked_for": 0,
            },
        ]
        with patch("cogs.debat.AI_ENGINE") as engine:
            engine.status.return_value = rows
            engine.can_answer.return_value = True
            warnings = DebateCog._availability_warnings("auto", "gemini")
        self.assertTrue(
            any("Gemini" in warning and "42" in warning for warning in warnings)
        )

    def test_warns_when_a_chosen_backend_has_no_key(self) -> None:
        rows = [
            {
                "backend": "mistral",
                "label": "Mistral",
                "configured": False,
                "blocked_for": 0,
            }
        ]
        with patch("cogs.debat.AI_ENGINE") as engine:
            engine.status.return_value = rows
            engine.can_answer.return_value = True
            warnings = DebateCog._availability_warnings("mistral")
        self.assertTrue(any("Mistral" in warning for warning in warnings))


class TestDebateMessages(unittest.TestCase):
    def _session(self) -> DebateSession:
        return DebateSession(
            channel=None,  # type: ignore[arg-type]
            guild_id=1,
            backend_a="auto",
            backend_b="gemini",
            topic="salut",
            max_turns=0,
            initiator_id=1,
        )

    def test_choices_cover_every_configured_backend(self) -> None:
        values = {choice.value for choice in _MODEL_CHOICES}
        self.assertIn("auto", values)
        self.assertIn("openai", values)
        self.assertIn("gemini", values)
        self.assertNotIn("auto", {choice.value for choice in _GUEST_CHOICES})

    def test_roles_alternate_between_the_two_speakers(self) -> None:
        session = self._session()
        session.transcript.append(
            {"speaker": "a", "name": "Cocomu", "text": "Salut Gemini !"}
        )
        session.transcript.append(
            {"speaker": "b", "name": "Gemini", "text": "Salut Cocomu !"}
        )

        for_a = DebateCog._build_messages(session, "a")
        self.assertEqual([m["role"] for m in for_a[1:]], ["assistant", "user"])

        for_b = DebateCog._build_messages(session, "b")
        self.assertEqual([m["role"] for m in for_b[1:]], ["user", "assistant"])

    def test_first_turn_opens_on_the_requested_topic(self) -> None:
        session = self._session()
        messages = DebateCog._build_messages(session, "a")
        self.assertEqual(messages[-1]["role"], "user")
        self.assertIn("salut", messages[-1]["content"])


if __name__ == "__main__":
    unittest.main()
