"""Tests de l'affiche de tribunal du procès communautaire."""
from __future__ import annotations

import io
import unittest

from PIL import Image

from cogs.proces import build_courtroom_card


def _fake_avatar_png() -> bytes:
    image = Image.new("RGB", (128, 128), (120, 90, 200))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class TestCourtroomCard(unittest.TestCase):
    def test_card_is_a_valid_png_of_expected_size(self) -> None:
        card = build_courtroom_card(_fake_avatar_png(), "MathisB11")
        image = Image.open(card)
        self.assertEqual(image.format, "PNG")
        self.assertEqual(image.size, (900, 520))

    def test_card_without_avatar_uses_placeholder(self) -> None:
        card = build_courtroom_card(None, "")
        image = Image.open(card)
        self.assertEqual(image.size, (900, 520))

    def test_card_with_corrupt_avatar_falls_back(self) -> None:
        card = build_courtroom_card(b"not-an-image", "X")
        image = Image.open(card)
        self.assertEqual(image.size, (900, 520))


if __name__ == "__main__":
    unittest.main()
