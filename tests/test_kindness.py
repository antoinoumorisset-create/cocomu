"""Tests de détection des messages gentils."""
from __future__ import annotations

import unittest

from cogs.kindness import is_kind_message


class TestKindnessDetection(unittest.TestCase):
    def test_recognizes_common_kind_words(self) -> None:
        for content in (
            "merci",
            "Merci beaucoup !",
            "MERCI.",
            "merciii",
            "je te remercie",
            "de rien :)",
            "derien",
            "bravo à toi",
            "Bonne journée !",
            "bon courage pour demain",
            "c'est gentil",
            "t'es génial",
            "gg",
        ):
            with self.subTest(content=content):
                self.assertTrue(is_kind_message(content))

    def test_ignores_neutral_or_unrelated_messages(self) -> None:
        for content in (
            "",
            "salut ça va ?",
            "rendez-vous à 18h",
            "s'il te plaît",
            "fcgbjsd",
        ):
            with self.subTest(content=content):
                self.assertFalse(is_kind_message(content))

    def test_ignores_very_long_messages(self) -> None:
        self.assertFalse(is_kind_message("merci " + "a" * 500))


if __name__ == "__main__":
    unittest.main()
