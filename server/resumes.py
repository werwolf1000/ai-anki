"""Small, local resume text extractor. Original files are never retained."""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

MAX_FILE_BYTES = 5_000_000
MAX_TEXT_CHARS = 60_000
MAX_PDF_PAGES = 20
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _clean(text: str) -> str:
    text = re.sub(r"[\t\u00a0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()[:MAX_TEXT_CHARS]
    if len(text) < 10:
        raise ValueError("В файле не найден текст резюме")
    return text


def extract_resume(filename: str, content: bytes) -> str:
    if not content or len(content) > MAX_FILE_BYTES:
        raise ValueError("Размер файла должен быть от 1 байта до 5 МБ")
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".txt":
        try:
            return _clean(content.decode("utf-8-sig"))
        except UnicodeDecodeError:
            return _clean(content.decode("cp1251"))
    if suffix == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entry = archive.getinfo("word/document.xml")
                if entry.file_size > MAX_FILE_BYTES:
                    raise ValueError("Текст DOCX превышает допустимый размер")
                root = ElementTree.fromstring(archive.read(entry))
                paragraphs = ["".join(node.itertext()) for node in root.iter(f"{WORD_NS}p")]
                return _clean("\n".join(paragraphs))
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
            raise ValueError("Не удалось прочитать документ DOCX") from exc
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(content), strict=False)
            if len(reader.pages) > MAX_PDF_PAGES:
                raise ValueError("PDF содержит больше 20 страниц")
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
            return _clean(text)
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ValueError("Не удалось прочитать текст PDF") from exc
    raise ValueError("Поддерживаются PDF, DOCX и TXT")
