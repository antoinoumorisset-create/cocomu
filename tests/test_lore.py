"""Tests du lore collectif : stockage des propositions, votes et mémoire IA."""
from __future__ import annotations

import asyncio
import json
import unittest

from cogs.lore import FACTS_KEY, MAX_FACTS, LoreCog
from database import Database


class TestLoreStorage(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")

    def tearDown(self):
        self.db.close()

    def test_proposal_and_duplicate_detection(self):
        entry_id = self.db.create_lore_entry(1, 10, "Le vrai nom du serveur est Cocomu")
        entry = self.db.get_lore_entry(entry_id, 1)

        self.assertIsNotNone(entry)
        self.assertEqual(entry["status"], "proposed")
        self.assertEqual(entry["content"], "Le vrai nom du serveur est Cocomu")
        self.assertEqual(self.db.count_lore_entries(1, "proposed"), 1)
        self.assertEqual(self.db.count_pending_lore_by_author(1, 10), 1)

        # La déduplication ignore la casse et les espaces superflus.
        duplicate = self.db.find_lore_content(1, "  le vrai nom DU serveur est cocomu ")
        self.assertIsNotNone(duplicate)
        self.assertEqual(duplicate["id"], entry_id)

    def test_votes_are_unique_switchable_and_removable(self):
        entry_id = self.db.create_lore_entry(1, 10, "Fait à voter")

        self.assertEqual(self.db.set_lore_vote(entry_id, 20, 1), (1, 0))
        # Un même membre ne peut avoir qu'un vote : il bascule de 👍 à 👎.
        self.assertEqual(self.db.set_lore_vote(entry_id, 20, -1), (0, 1))
        self.assertEqual(self.db.set_lore_vote(entry_id, 21, 1), (1, 1))

        # La valeur doit correspondre pour retirer un vote précis.
        self.assertFalse(self.db.remove_lore_vote(entry_id, 20, 1))
        self.assertTrue(self.db.remove_lore_vote(entry_id, 20, -1))
        self.assertEqual(self.db.count_lore_votes(entry_id), (1, 0))

    def test_message_link_decision_and_deletion(self):
        entry_id = self.db.create_lore_entry(1, 10, "Fait canon")
        self.db.set_lore_message(entry_id, 999, 55)

        linked = self.db.get_lore_entry_by_message(999)
        self.assertIsNotNone(linked)
        self.assertEqual(linked["id"], entry_id)

        self.assertTrue(self.db.decide_lore_entry(entry_id, "canon"))
        # Une proposition déjà tranchée ne peut plus changer de statut.
        self.assertFalse(self.db.decide_lore_entry(entry_id, "rejected"))
        self.assertEqual([row["id"] for row in self.db.get_canon_lore(1)], [entry_id])

        self.assertTrue(self.db.delete_lore_entry(entry_id))
        self.assertIsNone(self.db.get_lore_entry(entry_id))
        self.assertEqual(self.db.count_lore_votes(entry_id), (0, 0))

    def test_expired_proposals_are_returned(self):
        fresh = self.db.create_lore_entry(1, 10, "Proposition récente")
        old = self.db.create_lore_entry(1, 11, "Proposition ancienne")
        self.db._conn.execute(
            "UPDATE lore_entries SET created_at = 0 WHERE id = ?", (old,)
        )
        self.db._conn.commit()

        expired_ids = [row["id"] for row in self.db.get_expired_lore(1000)]
        self.assertIn(old, expired_ids)
        self.assertNotIn(fresh, expired_ids)


class _StubDb:
    """Base minimale pour tester l'injection dans la mémoire IA sans Discord."""

    def __init__(self) -> None:
        self.config: dict[tuple[int, str], str] = {}
        self.decided: list[tuple[int, str]] = []

    def get_config(self, guild_id: int, key: str, default=None):
        return self.config.get((guild_id, key), default)

    def set_config_immediate(self, guild_id: int, key: str, value) -> None:
        self.config[(guild_id, key)] = value

    def decide_lore_entry(self, entry_id: int, status: str) -> bool:
        self.decided.append((entry_id, status))
        return True

    def facts(self, guild_id: int = 1) -> list[str]:
        return json.loads(self.config.get((guild_id, FACTS_KEY), "[]"))


class TestLoreMemoryInjection(unittest.TestCase):
    def _cog(self, stub: _StubDb) -> LoreCog:
        cog = LoreCog.__new__(LoreCog)
        cog.db = stub  # type: ignore[assignment]
        return cog

    def test_promote_adds_fact_and_marks_canon_without_duplicates(self):
        stub = _StubDb()
        cog = self._cog(stub)
        entry = {"id": 7, "guild_id": 1, "content": "Le fondateur est Antoine"}

        ok, content = cog._promote(entry)
        self.assertTrue(ok)
        self.assertEqual(content, "Le fondateur est Antoine")
        self.assertEqual(stub.facts(), ["Le fondateur est Antoine"])
        self.assertEqual(stub.decided, [(7, "canon")])

        # Re-valider le même fait ne le duplique pas.
        cog._promote(entry)
        self.assertEqual(stub.facts(), ["Le fondateur est Antoine"])

    def test_promote_refuses_when_memory_is_full(self):
        stub = _StubDb()
        stub.config[(1, FACTS_KEY)] = json.dumps([f"fait {i}" for i in range(MAX_FACTS)])
        cog = self._cog(stub)

        ok, reason = cog._promote({"id": 8, "guild_id": 1, "content": "Nouveau fait"})
        self.assertFalse(ok)
        self.assertIn("pleine", reason)
        self.assertEqual(stub.decided, [])

    def test_remove_fact_cleans_memory(self):
        stub = _StubDb()
        stub.config[(1, FACTS_KEY)] = json.dumps(["garder", "retirer"])
        cog = self._cog(stub)

        self.assertTrue(cog._remove_fact(1, "retirer"))
        self.assertEqual(stub.facts(), ["garder"])
        self.assertFalse(cog._remove_fact(1, "absent"))

    def test_threshold_falls_back_on_invalid_config(self):
        stub = _StubDb()
        cog = self._cog(stub)
        self.assertEqual(cog._threshold(1), 5)

        stub.config[(1, "lore_threshold")] = "pas un nombre"
        self.assertEqual(cog._threshold(1), 5)

        stub.config[(1, "lore_threshold")] = "12"
        self.assertEqual(cog._threshold(1), 12)

        stub.config[(1, "lore_threshold")] = "999"
        self.assertEqual(cog._threshold(1), 50)


class TestLoreAutomaticDecision(unittest.TestCase):
    """Vérifie que le seuil de votes tranche vraiment une proposition."""

    def setUp(self):
        self.db = Database(":memory:")
        self.cog = LoreCog.__new__(LoreCog)
        self.cog.db = self.db  # type: ignore[assignment]
        self.cog.bot = type("_Bot", (), {"get_channel": lambda _self, _cid: None})()

    def tearDown(self):
        self.db.close()

    def test_net_threshold_promotes_to_canon(self):
        entry_id = self.db.create_lore_entry(1, 10, "Fait validé par la communauté")
        for user_id in range(20, 25):
            self.db.set_lore_vote(entry_id, user_id, 1)

        asyncio.run(self.cog._evaluate(entry_id))

        self.assertEqual(self.db.get_lore_entry(entry_id)["status"], "canon")
        self.assertIn("Fait validé par la communauté", self.cog._get_facts(1))

    def test_net_threshold_rejects_proposal(self):
        entry_id = self.db.create_lore_entry(1, 10, "Fait refusé par la communauté")
        for user_id in range(20, 25):
            self.db.set_lore_vote(entry_id, user_id, -1)

        asyncio.run(self.cog._evaluate(entry_id))

        self.assertEqual(self.db.get_lore_entry(entry_id)["status"], "rejected")
        self.assertNotIn("Fait refusé par la communauté", self.cog._get_facts(1))

    def test_below_threshold_keeps_proposal_open(self):
        entry_id = self.db.create_lore_entry(1, 10, "Fait encore discuté")
        for user_id in range(20, 24):
            self.db.set_lore_vote(entry_id, user_id, 1)

        asyncio.run(self.cog._evaluate(entry_id))

        self.assertEqual(self.db.get_lore_entry(entry_id)["status"], "proposed")


if __name__ == "__main__":
    unittest.main()
