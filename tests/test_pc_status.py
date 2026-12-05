import unittest

from cogs.pc_status import is_pc_status_request


class TestPcStatusRequestDetection(unittest.TestCase):
    def test_detects_natural_hardware_status_questions(self) -> None:
        for text in (
            "Quel est le pourcentage de ma batterie ?",
            "QUELLE EST LE POURCENT DE MA BATERIS",
            "Combien de RAM est utilisée ?",
            "C'est quoi le pourcentage processeur actuel ?",
            "Donne-moi l'état du CPU",
        ):
            with self.subTest(text=text):
                self.assertTrue(is_pc_status_request(text))

    def test_does_not_capture_general_hardware_questions(self) -> None:
        self.assertFalse(is_pc_status_request("C'est quoi la RAM ?"))
        self.assertFalse(is_pc_status_request("Tu peux m'aider avec mon PC ?"))


if __name__ == "__main__":
    unittest.main()
