from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cogs.progression import level_for_xp, xp_for_level
from cogs.combat import CombatCommands, RARITIES
from database import Database


class TestVoiceXpStorage(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "progression.sqlite3"
        self.db = Database(str(self.path))

    def tearDown(self):
        self.db.close()
        self.temp_dir.cleanup()

    def test_voice_xp_is_limited_to_one_award_per_minute(self):
        self.db.ensure_voice_xp_activity(1, 2, 1000)

        self.assertFalse(self.db.claim_voice_xp(1, 2, 1059))
        self.assertTrue(self.db.claim_voice_xp(1, 2, 1060))
        self.assertFalse(self.db.claim_voice_xp(1, 2, 1060))
        self.assertTrue(self.db.claim_voice_xp(1, 2, 1120))

    def test_joining_voice_resets_the_award_cooldown(self):
        self.db.ensure_voice_xp_activity(1, 2, 1000)
        self.db.mark_voice_xp_activity(1, 2, 1100)

        self.assertFalse(self.db.claim_voice_xp(1, 2, 1159))
        self.assertTrue(self.db.claim_voice_xp(1, 2, 1160))

    def test_voice_award_timestamp_survives_database_reopen(self):
        self.db.ensure_voice_xp_activity(1, 2, 1000)
        self.db.close()
        self.db = Database(str(self.path))

        self.assertFalse(self.db.claim_voice_xp(1, 2, 1059))
        self.assertTrue(self.db.claim_voice_xp(1, 2, 1060))


class TestLevelThresholds(unittest.TestCase):
    def test_level_thresholds_match_existing_xp_curve(self):
        self.assertEqual(level_for_xp(0), 0)
        self.assertEqual(level_for_xp(xp_for_level(1) - 1), 0)
        self.assertEqual(level_for_xp(xp_for_level(1)), 1)
        self.assertEqual(level_for_xp(xp_for_level(5)), 5)

    def test_combat_and_role_reward_slash_commands_are_registered(self):
        command_names = {command.name for command in CombatCommands.__cog_app_commands__}
        combat_group = next(
            command for command in CombatCommands.__cog_app_commands__
            if command.name == "combat"
        )

        self.assertIn("recompense-role", command_names)
        self.assertEqual(
            {command.name for command in combat_group.commands},
            {"defier", "configurer"},
        )
        self.assertEqual(set(RARITIES), {"Commun", "Rare", "Épique", "Légendaire"})


if __name__ == "__main__":
    unittest.main()
