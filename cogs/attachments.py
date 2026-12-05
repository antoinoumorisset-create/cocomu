"""Extraction sécurisée du texte et des images des pièces jointes Discord."""
from __future__ import annotations

import base64
from collections.abc import Sequence
from dataclasses import dataclass, field
from io import BytesIO
import zipfile

from docx import Document
from openpyxl import load_workbook
from PIL import Image, ImageOps
from pptx import Presentation
from pypdf import PdfReader
import pypdfium2 as pdfium


TEXT_FILE_EXTENSIONS: set[str] = {
    ".txt", ".md", ".markdown", ".rst", ".log",
    ".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx",
    ".json", ".jsonc", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".csv", ".tsv", ".xml", ".html", ".htm", ".css", ".scss", ".sass", ".less",
    ".sql", ".sh", ".bash", ".zsh", ".bat", ".cmd", ".ps1", ".psm1",
    ".java", ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hxx",
    ".rs", ".go", ".php", ".rb", ".kt", ".kts", ".swift", ".lua", ".pl", ".pm",
    ".r", ".m", ".mm", ".cs", ".vb", ".asm", ".s", ".tex", ".bib",
    ".vue", ".svelte", ".astro", ".dockerfile", ".gitignore", ".env",
    ".properties", ".gradle", ".groovy", ".dart", ".scala", ".clj", ".ex", ".exs",
    ".erl", ".hrl", ".hs", ".lhs", ".elm", ".nim", ".zig", ".v", ".sv", ".vhd",
    ".tf", ".hcl", ".proto", ".graphql", ".gql", ".ipynb",
}
IMAGE_FILE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff",
}
MAX_FILE_DOWNLOAD_BYTES = 5 * 1024 * 1024
MAX_TOTAL_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_CHARS_PER_FILE = 15000
MAX_TOTAL_ATTACHMENT_CHARS = 30000
MAX_IMAGES_PER_MESSAGE = 5
MAX_IMAGE_SIDE = 1600
MAX_IMAGE_PIXELS = 25_000_000
MAX_PDF_PAGES = 20
MAX_PDF_VISION_PAGES = 3
MAX_EMBEDDED_IMAGE_BYTES = 5 * 1024 * 1024
DOCUMENT_FILE_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"}
OFFICE_MEDIA_PREFIXES = {
    ".docx": "word/media/",
    ".pptx": "ppt/media/",
    ".xlsx": "xl/media/",
    ".xlsm": "xl/media/",
}


@dataclass(slots=True)
class AttachmentContent:
    text: str = ""
    images: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def is_supported_attachment(filename: str, content_type: str) -> bool:
    from pathlib import PurePosixPath, PureWindowsPath

    extension = PurePosixPath(filename).suffix.lower() or PureWindowsPath(filename).suffix.lower()
    media_type = content_type.lower().split(";", 1)[0].strip()
    return (
        extension in TEXT_FILE_EXTENSIONS
        or extension in IMAGE_FILE_EXTENSIONS
        or extension in DOCUMENT_FILE_EXTENSIONS
        or media_type == "application/pdf"
        or media_type.startswith(("text/", "image/"))
    )


def build_ollama_chat_payload(
    model: str,
    messages: Sequence[dict],
    images: Sequence[str] = (),
) -> dict:
    """Construit un payload chat Ollama sans modifier l'historique fourni."""
    payload_messages = [dict(message) for message in messages]
    if images:
        for message in reversed(payload_messages):
            if message.get("role") == "user":
                message["images"] = list(images)
                break
        else:
            raise ValueError("Impossible d'associer les images à un message utilisateur.")
    payload = {"model": model, "messages": payload_messages, "stream": False}
    if images:
        payload["options"] = {"num_ctx": 8192}
    return payload


def decode_text(raw: bytes) -> str:
    """Décode du texte en tolérant les encodages courants."""
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def prepare_image_for_ollama(raw: bytes) -> str:
    """Redimensionne une image et la renvoie en base64 JPEG pour l'API Ollama."""
    with Image.open(BytesIO(raw)) as source:
        source.seek(0)
        if source.width * source.height > MAX_IMAGE_PIXELS:
            raise ValueError("image trop grande en nombre de pixels")
        image = ImageOps.exif_transpose(source)
        image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        if image.mode in ("RGBA", "LA"):
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, "white")
            background.paste(rgba, mask=rgba.getchannel("A"))
            image = background
        else:
            image = image.convert("RGB")

        output = BytesIO()
        image.save(output, format="JPEG", quality=85, optimize=True)
    return base64.b64encode(output.getvalue()).decode("ascii")


def process_attachment(
    filename: str,
    content_type: str,
    raw: bytes,
    *,
    remaining_images: int = MAX_IMAGES_PER_MESSAGE,
) -> AttachmentContent:
    """Extrait le texte ou prépare les images d'une pièce jointe courante."""
    from pathlib import PurePosixPath, PureWindowsPath

    extension = PurePosixPath(filename).suffix.lower() or PureWindowsPath(filename).suffix.lower()
    media_type = content_type.lower().split(";", 1)[0].strip()

    if extension in IMAGE_FILE_EXTENSIONS or media_type.startswith("image/"):
        if remaining_images <= 0:
            return AttachmentContent(
                notes=[f"Image « {filename} » non analysée (limite d'images atteinte)."]
            )
        return AttachmentContent(
            text=f"Image jointe : {filename}.",
            images=[prepare_image_for_ollama(raw)],
        )

    if extension == ".pdf" or media_type == "application/pdf":
        return _process_pdf(filename, raw, remaining_images)
    if extension in {".docx"}:
        text = _extract_docx(raw)
    elif extension in {".xlsx", ".xlsm"}:
        text = _extract_xlsx(raw)
    elif extension == ".pptx":
        text = _extract_pptx(raw)
    elif extension in TEXT_FILE_EXTENSIONS or media_type.startswith("text/"):
        text = decode_text(raw)
    else:
        return AttachmentContent(
            notes=[f"Fichier « {filename} » non pris en charge; son contenu n'a pas été envoyé au modèle."]
        )

    text = _truncate(text.strip())
    images = (
        _extract_office_images(raw, OFFICE_MEDIA_PREFIXES[extension], remaining_images)
        if extension in OFFICE_MEDIA_PREFIXES
        else []
    )
    return AttachmentContent(
        text=(
            f"Contenu du fichier « {filename} » :\n{text}"
            if text
            else f"Le fichier « {filename} » ne contient pas de texte extractible."
        ),
        images=images,
        notes=[] if text else [f"Aucun texte extractible dans « {filename} »."],
    )


def _process_pdf(filename: str, raw: bytes, remaining_images: int) -> AttachmentContent:
    reader = PdfReader(BytesIO(raw), strict=False)
    page_count = len(reader.pages)
    text_parts: list[str] = []
    images: list[str] = []

    for page_number in range(min(page_count, MAX_PDF_PAGES)):
        page = reader.pages[page_number]
        text = page.extract_text() or ""
        if text.strip():
            text_parts.append(f"[Page {page_number + 1}]\n{text.strip()}")
        if (
            page_number < MAX_PDF_VISION_PAGES
            and len(images) < min(remaining_images, MAX_PDF_VISION_PAGES)
        ):
            image = _render_pdf_page(raw, page_number)
            if image:
                images.append(image)

    text = _truncate("\n\n".join(text_parts))
    notes = []
    if not text and not images:
        notes.append(f"Le PDF « {filename} » ne contient pas de texte extractible.")
    if page_count > MAX_PDF_PAGES:
        notes.append(f"PDF limité aux {MAX_PDF_PAGES} premières pages sur {page_count}.")
    if images:
        notes.append(f"Pages visuelles du PDF « {filename} » envoyées au modèle vision.")
    return AttachmentContent(
        text=f"Texte extrait du PDF « {filename} » :\n{text}" if text else "",
        images=images,
        notes=notes,
    )


def _render_pdf_page(raw: bytes, page_number: int) -> str | None:
    pdf = pdfium.PdfDocument(raw)
    try:
        page = pdf[page_number]
        try:
            width, height = page.get_size()
            if width <= 0 or height <= 0:
                return None
            scale = min(1.5, MAX_IMAGE_SIDE / max(width, height))
            bitmap = page.render(scale=scale)
            output = BytesIO()
            bitmap.to_pil().save(output, format="JPEG", quality=85)
            return prepare_image_for_ollama(output.getvalue())
        finally:
            page.close()
    finally:
        pdf.close()


def _extract_docx(raw: bytes) -> str:
    document = Document(BytesIO(raw))
    parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return _truncate("\n".join(parts))


def _extract_xlsx(raw: bytes) -> str:
    workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    parts: list[str] = []
    try:
        for sheet in workbook.worksheets:
            parts.append(f"[Feuille : {sheet.title}]")
            for row in sheet.iter_rows(values_only=True):
                values = [str(value) for value in row if value is not None]
                if values:
                    parts.append(" | ".join(values))
                if sum(map(len, parts)) >= MAX_CHARS_PER_FILE:
                    return _truncate("\n".join(parts))
    finally:
        workbook.close()
    return _truncate("\n".join(parts))


def _extract_pptx(raw: bytes) -> str:
    presentation = Presentation(BytesIO(raw))
    parts: list[str] = []
    for number, slide in enumerate(presentation.slides, start=1):
        slide_parts: list[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                text = shape.text.strip()
                if text:
                    slide_parts.append(text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    slide_parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        if slide_parts:
            parts.append(f"[Diapositive {number}]\n" + "\n".join(slide_parts))
        if sum(map(len, parts)) >= MAX_CHARS_PER_FILE:
            break
    return _truncate("\n\n".join(parts))


def _extract_office_images(raw: bytes, prefix: str, limit: int) -> list[str]:
    if limit <= 0:
        return []
    images: list[str] = []
    total_bytes = 0
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        for item in sorted(archive.infolist(), key=lambda entry: entry.filename):
            if not item.filename.startswith(prefix) or item.is_dir():
                continue
            extension = item.filename.rsplit(".", 1)[-1].lower()
            if (
                f".{extension}" not in IMAGE_FILE_EXTENSIONS
                or item.file_size > MAX_EMBEDDED_IMAGE_BYTES
            ):
                continue
            if total_bytes + item.file_size > MAX_FILE_DOWNLOAD_BYTES * 2:
                break
            images.append(prepare_image_for_ollama(archive.read(item)))
            total_bytes += item.file_size
            if len(images) >= limit:
                break
    return images


def _truncate(text: str) -> str:
    if len(text) <= MAX_CHARS_PER_FILE:
        return text
    return text[:MAX_CHARS_PER_FILE] + f"\n... [fichier tronqué à {MAX_CHARS_PER_FILE} caractères]"
