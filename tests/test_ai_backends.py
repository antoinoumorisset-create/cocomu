"""Tests de disponibilité des fournisseurs de réponses IA."""
from __future__ import annotations

import asyncio
import unittest

from cogs.ai_backends import (
    BackendError,
    backend_chain,
    build_deepseek_chat_payload,
    classify_backend_error,
    unavailable_backend_message,
)
from cogs.ai_engine import AiEngine, AiSettings, AllBackendsFailed, fit_messages
from cogs.ai_personality import clean_ai_text
from config import AI_DEFAULT_BACKEND, DEEPSEEK_MODEL, OLLAMA_MODEL


class TestUnavailableBackendMessage(unittest.TestCase):
    def test_project_defaults_to_fast_local_model(self) -> None:
        self.assertEqual(AI_DEFAULT_BACKEND, "gemini")
        self.assertEqual(DEEPSEEK_MODEL, "deepseek-flash")
        self.assertEqual(OLLAMA_MODEL, "qwen3:4b-instruct")

    def test_auto_accepts_any_configured_backend(self) -> None:
        self.assertIsNone(
            unavailable_backend_message(
                "auto",
                groq_api_key="",
                openrouter_api_key="openrouter-key",
                deepseek_api_key="",
                ollama_enabled=False,
            )
        )
        self.assertIsNone(
            unavailable_backend_message(
                "auto",
                groq_api_key="",
                openrouter_api_key="",
                deepseek_api_key="",
                ollama_enabled=True,
            )
        )

    def test_auto_explains_when_no_backend_is_available(self) -> None:
        message = unavailable_backend_message(
            "auto",
            groq_api_key="",
            openrouter_api_key="",
            deepseek_api_key="",
            ollama_enabled=False,
        )

        self.assertIn("Aucun backend IA", message or "")
        self.assertIn("OPENROUTER_API_KEY", message or "")

    def test_selected_backend_requires_its_own_configuration(self) -> None:
        message = unavailable_backend_message(
            "openrouter",
            groq_api_key="groq-key",
            openrouter_api_key="",
            deepseek_api_key="",
            ollama_enabled=True,
        )

        self.assertIn("OPENROUTER_API_KEY", message or "")

    def test_selected_available_backend_is_accepted(self) -> None:
        self.assertIsNone(
            unavailable_backend_message(
                "ollama",
                groq_api_key="",
                openrouter_api_key="",
                deepseek_api_key="",
                ollama_enabled=True,
            )
        )

    def test_disabled_and_unknown_backends_are_explained(self) -> None:
        disabled = unavailable_backend_message(
            "ollama",
            groq_api_key="",
            openrouter_api_key="",
            deepseek_api_key="",
            ollama_enabled=False,
        )
        unknown = unavailable_backend_message(
            "invalid",
            groq_api_key="",
            openrouter_api_key="",
            deepseek_api_key="",
            ollama_enabled=True,
        )

        self.assertIn("Ollama est désactivé", disabled or "")
        self.assertIn("Backend IA inconnu", unknown or "")

    def test_deepseek_requires_its_key_and_accepts_it_when_configured(self) -> None:
        self.assertIn(
            "DEEPSEEK_API_KEY",
            unavailable_backend_message(
                "deepseek",
                groq_api_key="",
                openrouter_api_key="",
                deepseek_api_key="",
                ollama_enabled=True,
            ) or "",
        )
        self.assertIsNone(
            unavailable_backend_message(
                "deepseek",
                groq_api_key="",
                openrouter_api_key="",
                deepseek_api_key="configured",
                ollama_enabled=False,
            )
        )

    def test_deepseek_image_payload_uses_openai_compatible_image_parts(self) -> None:
        messages = [{"role": "user", "content": "Que vois-tu ?"}]
        payload = build_deepseek_chat_payload("deepseek-flash", messages, ["abc123"])

        self.assertEqual(payload["model"], "deepseek-flash")
        self.assertEqual(payload["messages"][0]["content"][0]["text"], "Que vois-tu ?")
        self.assertEqual(
            payload["messages"][0]["content"][1]["image_url"]["url"],
            "data:image/jpeg;base64,abc123",
        )
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertEqual(messages[0]["content"], "Que vois-tu ?")


class TestBackendChain(unittest.TestCase):
    """Le repli doit être prévisible : fournisseur choisi puis Ollama d'abord."""

    ALL = {
        "deepseek": True,
        "gemini": True,
        "ollama": True,
        "groq": True,
        "openrouter": True,
    }

    def test_deepseek_falls_back_to_ollama_then_apis(self) -> None:
        self.assertEqual(
            backend_chain("deepseek", self.ALL),
            ["deepseek", "ollama", "gemini", "groq", "openrouter"],
        )

    def test_auto_uses_the_same_priority(self) -> None:
        self.assertEqual(
            backend_chain("auto", self.ALL),
            ["deepseek", "gemini", "ollama", "groq", "openrouter"],
        )

    def test_unknown_or_unconfigured_backends_are_skipped(self) -> None:
        chain = backend_chain(
            "deepseek",
            {
                "deepseek": False,
                "gemini": False,
                "ollama": True,
                "groq": False,
                "openrouter": False,
            },
        )
        self.assertEqual(chain, ["ollama"])
        self.assertEqual(backend_chain("inconnu", self.ALL)[0], "deepseek")

    def test_images_only_use_vision_capable_backends(self) -> None:
        self.assertEqual(
            backend_chain("auto", self.ALL, has_images=True),
            ["deepseek", "gemini", "ollama"],
        )


class TestBackendErrors(unittest.TestCase):
    def test_insufficient_balance_is_not_retried(self) -> None:
        error = classify_backend_error(
            "deepseek", 402, "Insufficient Balance"
        )
        self.assertEqual(error.kind, "balance")
        self.assertFalse(error.retryable)
        self.assertGreaterEqual(error.cooldown or 0, 60)

    def test_rate_limit_and_server_errors_are_retryable(self) -> None:
        self.assertTrue(classify_backend_error("groq", 429, "rate limit").retryable)
        self.assertTrue(classify_backend_error("groq", 503, "unavailable").retryable)
        self.assertFalse(classify_backend_error("groq", 401, "no key").retryable)

    def test_openai_out_of_credits_is_a_balance_error(self) -> None:
        error = classify_backend_error(
            "openai",
            429,
            "You have no credits remaining. Add credits to continue using the API.",
        )
        self.assertEqual(error.kind, "balance")
        self.assertFalse(error.retryable)

    def test_mistral_subscription_required_is_a_balance_error(self) -> None:
        error = classify_backend_error(
            "mistral",
            402,
            "You need a subscription to access this API.",
        )
        self.assertEqual(error.kind, "balance")
        self.assertFalse(error.retryable)
        self.assertIn("abonnement", error.message)

    def test_mistral_missing_key_is_explained(self) -> None:
        message = unavailable_backend_message(
            "mistral",
            groq_api_key="",
            openrouter_api_key="",
            deepseek_api_key="",
            ollama_enabled=False,
        )
        self.assertIsNotNone(message)
        self.assertIn("MISTRAL_API_KEY", message or "")


class TestEngineFallback(unittest.TestCase):
    def _settings(self, **overrides) -> AiSettings:
        values = {
            "deepseek_api_key": "deepseek-key",
            "deepseek_model": "deepseek-flash",
            "ollama_enabled": True,
            "ollama_model": "qwen3:8b",
            "groq_api_key": "",
            "openrouter_api_key": "",
        }
        values.update(overrides)
        return AiSettings(**values)

    def test_failed_deepseek_falls_back_to_ollama_and_quarantines_it(self) -> None:
        settings = self._settings()
        engine = AiEngine(settings_factory=lambda: settings)
        calls: list[str] = []

        async def fake_call(backend, messages, *, images, temperature, max_tokens, settings):
            calls.append(backend)
            if backend == "deepseek":
                raise BackendError(
                    "deepseek",
                    "crédit ou quota épuisé",
                    kind="balance",
                    status=402,
                    cooldown=300,
                )
            return "Salut, je réponds en local !", "qwen3:8b"

        engine._call = fake_call  # type: ignore[assignment]
        messages = [{"role": "user", "content": "Bonjour"}]

        first = asyncio.run(engine.generate(messages, selected="deepseek"))
        self.assertEqual(first.backend, "ollama")
        self.assertEqual(first.label, "Ollama (local) (qwen3:8b)")
        self.assertTrue(first.fallback)
        self.assertEqual(calls, ["deepseek", "ollama"])

        # DeepSeek est en quarantaine : le message suivant ne le contacte plus.
        second = asyncio.run(engine.generate(messages, selected="deepseek"))
        self.assertEqual(second.backend, "ollama")
        self.assertEqual(calls, ["deepseek", "ollama", "ollama"])

    def test_total_failure_explains_the_user_what_to_fix(self) -> None:
        settings = self._settings()
        engine = AiEngine(settings_factory=lambda: settings)

        async def fake_call(backend, messages, *, images, temperature, max_tokens, settings):
            if backend == "deepseek":
                raise BackendError(
                    "deepseek", "crédit ou quota épuisé", kind="balance", cooldown=300
                )
            raise BackendError("ollama", "connexion impossible", kind="network", cooldown=30)

        engine._call = fake_call  # type: ignore[assignment]

        with self.assertRaises(AllBackendsFailed) as context:
            asyncio.run(
                engine.generate(
                    [{"role": "user", "content": "Bonjour"}],
                    selected="deepseek",
                )
            )

        message = context.exception.friendly_message()
        self.assertIn("DeepSeek", message)
        self.assertIn("crédit", message)
        self.assertIn("Ollama", message)


class TestMistralProvider(unittest.TestCase):
    def test_call_mistral_uses_openai_compatible_payload(self) -> None:
        settings = AiSettings(
            mistral_api_key="mistral-key",
            mistral_model="ministral-3b-latest",
            mistral_base_url="https://api.mistral.ai/v1",
        )
        engine = AiEngine(settings_factory=lambda: settings)
        captured: dict = {}

        async def fake_compatible(backend, url, payload, headers, *, timeout):
            captured.update(
                backend=backend, url=url, payload=payload, headers=headers
            )
            return "Bonjour !"

        engine._call_openai_compatible = fake_compatible  # type: ignore[assignment]
        text, model = asyncio.run(
            engine._call_mistral(
                [{"role": "user", "content": "salut"}], 0.7, 128, settings
            )
        )

        self.assertEqual(text, "Bonjour !")
        self.assertEqual(model, "ministral-3b-latest")
        self.assertEqual(captured["backend"], "mistral")
        self.assertEqual(
            captured["url"], "https://api.mistral.ai/v1/chat/completions"
        )
        self.assertEqual(captured["headers"]["Authorization"], "Bearer mistral-key")
        self.assertEqual(captured["payload"]["model"], "ministral-3b-latest")
        self.assertEqual(captured["payload"]["max_tokens"], 128)
        self.assertEqual(captured["payload"]["temperature"], 0.7)


class TestCerebrasProvider(unittest.TestCase):
    def test_call_cerebras_uses_openai_compatible_payload(self) -> None:
        settings = AiSettings(
            cerebras_api_key="cerebras-key",
            cerebras_model="qwen-3.8-27b",
            cerebras_base_url="https://api.cerebras.ai/v1",
        )
        engine = AiEngine(settings_factory=lambda: settings)
        captured: dict = {}

        async def fake_compatible(backend, url, payload, headers, *, timeout):
            captured.update(
                backend=backend, url=url, payload=payload, headers=headers
            )
            return "Salut !"

        engine._call_openai_compatible = fake_compatible  # type: ignore[assignment]
        text, model = asyncio.run(
            engine._call_cerebras(
                [{"role": "user", "content": "salut"}], 0.7, 256, settings
            )
        )

        self.assertEqual(text, "Salut !")
        self.assertEqual(model, "qwen-3.8-27b")
        self.assertEqual(captured["backend"], "cerebras")
        self.assertEqual(
            captured["url"], "https://api.cerebras.ai/v1/chat/completions"
        )
        self.assertEqual(captured["headers"]["Authorization"], "Bearer cerebras-key")
        self.assertEqual(captured["payload"]["model"], "qwen-3.8-27b")
        self.assertNotIn("reasoning_effort", captured["payload"])

    def test_cerebras_missing_key_is_explained(self) -> None:
        message = unavailable_backend_message(
            "cerebras",
            groq_api_key="",
            openrouter_api_key="",
            deepseek_api_key="",
            ollama_enabled=False,
        )
        self.assertIsNotNone(message)
        self.assertIn("CEREBRAS_API_KEY", message)


class TestOpenRouterFreeFallback(unittest.TestCase):
    def _settings(self) -> AiSettings:
        return AiSettings(
            openrouter_api_key="openrouter-key",
            openrouter_base_url="https://openrouter.ai/api/v1",
            openrouter_model="openai/gpt-4o-mini",
        )

    def test_balance_error_switches_to_the_free_model(self) -> None:
        settings = self._settings()
        engine = AiEngine(settings_factory=lambda: settings)
        seen: list[str] = []

        async def fake_compatible(backend, url, payload, headers, *, timeout):
            seen.append(payload["model"])
            if payload["model"] != "openrouter/free":
                raise BackendError(
                    "openrouter", "crédit ou quota épuisé", kind="balance", cooldown=300
                )
            return "Réponse gratuite"

        engine._call_openai_compatible = fake_compatible  # type: ignore[assignment]
        text, model = asyncio.run(
            engine._call_openrouter(
                [{"role": "user", "content": "salut"}], 0.7, 128, settings
            )
        )

        self.assertEqual(text, "Réponse gratuite")
        self.assertEqual(model, "openrouter/free")
        self.assertEqual(seen, ["openai/gpt-4o-mini", "openrouter/free"])

    def test_auth_error_does_not_switch_to_the_free_model(self) -> None:
        settings = self._settings()
        engine = AiEngine(settings_factory=lambda: settings)
        seen: list[str] = []

        async def fake_compatible(backend, url, payload, headers, *, timeout):
            seen.append(payload["model"])
            raise BackendError("openrouter", "clé refusée", kind="auth", cooldown=600)

        engine._call_openai_compatible = fake_compatible  # type: ignore[assignment]
        with self.assertRaises(BackendError):
            asyncio.run(
                engine._call_openrouter(
                    [{"role": "user", "content": "salut"}], 0.7, 128, settings
                )
            )
        self.assertEqual(seen, ["openai/gpt-4o-mini"])


class TestMessageBudget(unittest.TestCase):
    def test_keeps_system_prompt_and_latest_turns(self) -> None:
        messages = [{"role": "system", "content": "system"}] + [
            {"role": "user", "content": "x" * 100} for _ in range(10)
        ]
        trimmed = fit_messages(messages, max_chars=350)

        self.assertEqual(trimmed[0], {"role": "system", "content": "system"})
        self.assertEqual(trimmed[-1], messages[-1])
        self.assertLess(len(trimmed), len(messages))

    def test_oversized_old_message_does_not_erase_older_context(self) -> None:
        messages = [
            {"role": "system", "content": "S" * 50},
            {"role": "user", "content": "ancien contexte"},
            {"role": "assistant", "content": "x" * 400},
            {"role": "user", "content": "question actuelle"},
        ]

        trimmed = fit_messages(messages, max_chars=120)

        contents = [message["content"] for message in trimmed]
        self.assertIn("ancien contexte", contents)
        self.assertEqual(contents[-1], "question actuelle")
        self.assertNotIn("x" * 400, contents)


class TestOllamaModelChoice(unittest.TestCase):
    def test_missing_model_never_falls_back_to_arbitrary_model(self) -> None:
        settings = AiSettings(ollama_enabled=True, ollama_model="qwen3:8b")
        with self.assertRaises(BackendError) as context:
            AiEngine._choose_ollama_model(
                settings, {"tiny-random-test:99b", "all-minilm:latest"}, vision=False
            )
        self.assertIn("qwen3:8b", str(context.exception))

    def test_same_family_replacement_is_used_with_warning(self) -> None:
        settings = AiSettings(ollama_enabled=True, ollama_model="qwen3:8b")
        model = AiEngine._choose_ollama_model(
            settings, {"qwen2.5:7b"}, vision=False
        )
        self.assertEqual(model, "qwen2.5:7b")


class TestCleanAiText(unittest.TestCase):
    def test_removes_thinking_blocks(self) -> None:
        text = "```text\n<think>raisonnement secret</think>Réponse finale\n```"
        self.assertEqual(clean_ai_text(text), "Réponse finale")

    def test_hides_deepseek_thinking_tokens(self) -> None:
        text = "<｜begin▁of▁thinking｜>calcul<｜end▁of▁thinking｜>Voilà !"
        self.assertEqual(clean_ai_text(text), "Voilà !")

    def test_empty_artifacts_are_discarded(self) -> None:
        self.assertEqual(clean_ai_text("..."), "")
        self.assertEqual(clean_ai_text(""), "")



if __name__ == "__main__":
    unittest.main()
