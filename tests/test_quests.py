from __future__ import annotations

import unittest
import sqlite3
import threading

from cogs.quests import QuestSelectionView
from database import Database


class TestQuestSelectionView(unittest.TestCase):
    def test_options_show_assigned_quests_and_rewards(self):
        rows = [
            {
                "id": 17,
                "title": "Aider un nouveau",
                "description": "Répondre à une question d'un nouveau membre.",
                "xp_reward": 150,
                "role_id": None,
            },
            {
                "id": 18,
                "title": "Participer",
                "description": "Participer à une activité communautaire.",
                "xp_reward": 200,
                "role_id": 42,
            },
        ]
        view = QuestSelectionView(cog=None, owner_id=5, quests=rows)
        select = next(child for child in view.children if getattr(child, "custom_id", None) == "quest_select")

        self.assertEqual([option.value for option in select.options], ["17", "18"])
        self.assertIn("150 XP", select.options[0].description)
        self.assertIn("200 XP", select.options[1].description)

    def test_quest_menu_paginates_more_than_discord_option_limit(self):
        rows = [
            {"id": index, "title": f"Quête {index}", "description": "Description", "xp_reward": 100, "role_id": None}
            for index in range(1, 31)
        ]
        view = QuestSelectionView(cog=None, owner_id=5, quests=rows)
        select = next(child for child in view.children if getattr(child, "custom_id", None) == "quest_select")

        self.assertEqual(len(select.options), 25)
        self.assertTrue(any(getattr(child, "custom_id", "") == "quest_next" for child in view.children))

    def test_admin_menu_identifies_quest_owner(self):
        rows = [
            {"id": 17, "user_id": 42, "title": "Aider", "description": "Aider la communauté", "xp_reward": 150}
        ]
        view = QuestSelectionView(cog=None, owner_id=7, quests=rows, action="approve")
        select = next(child for child in view.children if getattr(child, "custom_id", None) == "quest_select")

        self.assertEqual(select.placeholder, "Choisis la quête à approuver")
        self.assertIn("Membre 42", select.options[0].description)


class TestQuestApprovalStorage(unittest.TestCase):
    def setUp(self):
        self.db = object.__new__(Database)
        self.db._conn = sqlite3.connect(":memory:")
        self.db._conn.row_factory = sqlite3.Row
        self.db._lock = threading.Lock()
        self.db._conn.execute(
            "CREATE TABLE quests ("
            "id INTEGER PRIMARY KEY, guild_id INTEGER, user_id INTEGER, title TEXT, description TEXT, "
            "xp_reward INTEGER, role_id INTEGER, status TEXT DEFAULT 'assigned', assigned_by INTEGER, "
            "created_at REAL, completed_at REAL)"
        )
        self.quest_id = self.db.create_quest(1, 2, "Aider", "Aider la communauté", 100, None, 3)

    def tearDown(self):
        self.db._conn.close()

    def test_member_submission_waits_for_admin_approval(self):
        self.assertTrue(self.db.request_quest_approval(1, 2, self.quest_id))
        self.assertEqual(self.db.get_quest(1, self.quest_id)["status"], "pending_approval")
        self.assertEqual(len(self.db.get_pending_quests(1)), 1)
        self.assertEqual(len(self.db.get_pending_quests(1, 2)), 1)
        self.assertEqual(len(self.db.get_pending_quests(1, 999)), 0)
        self.assertFalse(self.db.get_active_quests(1, 2))

    def test_only_pending_quest_can_be_completed_once(self):
        self.assertFalse(self.db.complete_quest(1, 2, self.quest_id))
        self.db.request_quest_approval(1, 2, self.quest_id)
        self.assertTrue(self.db.complete_quest(1, 2, self.quest_id))
        self.assertFalse(self.db.complete_quest(1, 2, self.quest_id))


if __name__ == "__main__":
    unittest.main()
