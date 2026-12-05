"""Tests de lecture des pièces jointes pour le modèle local."""
from __future__ import annotations

import base64
from io import BytesIO
import unittest

from docx import Document
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter

from cogs.attachments import (
    build_ollama_chat_payload,
    is_supported_attachment,
    process_attachment,
)


class TestAttachmentProcessing(unittest.TestCase):
    @staticmethod
    def png_bytes() -> bytes:
        image = Image.new("RGB", (4, 3), "red")
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    def test_image_is_prepared_as_a_valid_ollama_image(self) -> None:
        content = process_attachment("photo.png", "image/png", self.png_bytes())

        decoded = base64.b64decode(content.images[0])
        self.assertTrue(decoded.startswith(b"\xff\xd8"))
        self.assertIn("photo.png", content.text)

    def test_image_limit_is_reported_instead_of_claiming_it_was_analyzed(self) -> None:
        content = process_attachment(
            "photo.png",
            "image/png",
            self.png_bytes(),
            remaining_images=0,
        )

        self.assertFalse(content.images)
        self.assertIn("non analysée", content.notes[0])

    def test_plain_text_and_common_office_files_are_read(self) -> None:
        document = Document()
        document.add_paragraph("Bonjour depuis Word")
        document.add_picture(BytesIO(self.png_bytes()))
        docx = BytesIO()
        document.save(docx)

        workbook = Workbook()
        workbook.active.append(["Nom", "Valeur"])
        workbook.active.append(["test", 42])
        xlsx = BytesIO()
        workbook.save(xlsx)

        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text = "Bonjour depuis PowerPoint"
        pptx = BytesIO()
        presentation.save(pptx)

        self.assertIn(
            "café",
            process_attachment("notes.txt", "text/plain", "café".encode()).text,
        )
        docx_content = process_attachment("notes.docx", "", docx.getvalue())
        self.assertIn("Bonjour depuis Word", docx_content.text)
        self.assertEqual(len(docx_content.images), 1)
        self.assertIn("test | 42", process_attachment("tableau.xlsx", "", xlsx.getvalue()).text)
        self.assertIn(
            "Bonjour depuis PowerPoint",
            process_attachment("présentation.pptx", "", pptx.getvalue()).text,
        )

    def test_scanned_pdf_page_is_rendered_for_vision(self) -> None:
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        pdf = BytesIO()
        writer.write(pdf)

        content = process_attachment("scan.pdf", "application/pdf", pdf.getvalue())

        self.assertEqual(len(content.images), 1)

    def test_ollama_payload_attaches_images_to_latest_user_without_mutating_history(self) -> None:
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "ancienne question"},
            {"role": "assistant", "content": "ancienne réponse"},
            {"role": "user", "content": "que vois-tu ?"},
        ]
        payload = build_ollama_chat_payload("qwen3-vl:8b", messages, ["base64-image"])

        self.assertEqual(payload["model"], "qwen3-vl:8b")
        self.assertEqual(payload["messages"][-1]["images"], ["base64-image"])
        self.assertEqual(payload["options"]["num_ctx"], 8192)
        self.assertNotIn("images", messages[-1])

    def test_file_support_is_explicit(self) -> None:
        self.assertTrue(is_supported_attachment("report.pdf", "application/pdf"))
        self.assertTrue(is_supported_attachment("report", "application/pdf"))
        self.assertTrue(is_supported_attachment("photo.png", ""))
        self.assertFalse(is_supported_attachment("archive.zip", "application/zip"))


if __name__ == "__main__":
    unittest.main()
