"""Tests du cooldown appliqué aux réponses IA."""
from __future__ import annotations

import unittest

from cogs.ai_cooldown import check_ai_cooldown, clear_ai_cooldown


class TestAiCooldown(unittest.TestCase):
    def test_blocks_a_second_call_for_the_same_user(self) -> None:
        clear_ai_cooldown()

        allowed, remaining = check_ai_cooldown(9001, 9002, seconds=30)
        self.assertTrue(allowed)
        self.assertEqual(remaining, 0.0)

        allowed, remaining = check_ai_cooldown(9001, 9002, seconds=30)
        self.assertFalse(allowed)
        self.assertGreater(remaining, 25)

    def test_other_users_are_not_blocked(self) -> None:
        clear_ai_cooldown()

        self.assertTrue(check_ai_cooldown(9101, 9102, seconds=30)[0])
        self.assertTrue(check_ai_cooldown(9103, 9102, seconds=30)[0])

    def test_zero_delay_disables_the_cooldown(self) -> None:
        self.assertTrue(check_ai_cooldown(9201, 9202, seconds=0)[0])
        self.assertTrue(check_ai_cooldown(9201, 9202, seconds=0)[0])


if __name__ == "__main__":
    unittest.main()
