"""Bounded imports of user-owned interview question material."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from server.resumes import MAX_FILE_BYTES, extract_resume


def parse_question_file(filename: str, content: bytes) -> tuple[list[dict], str | None]:
    """Return structured rows or text for AI extraction; never retain the file."""
    if not content or len(content) > MAX_FILE_BYTES:
        raise ValueError("Размер файла должен быть от 1 байта до 5 МБ")
    suffix = Path(filename or "").suffix.casefold()
    if suffix in (".json", ".csv", ".txt", ".md"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1251")
        if suffix == ".json":
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError("Некорректный JSON") from exc
            rows = payload.get("questions") if isinstance(payload, dict) else payload
            if not isinstance(rows, list):
                raise ValueError("JSON должен содержать массив вопросов")
            return rows[:100], None
        if suffix == ".csv":
            rows = list(csv.DictReader(io.StringIO(text)))
            return rows[:100], None
        return [], text[:18000]
    if suffix in (".pdf", ".docx"):
        return [], extract_resume(filename, content)[:18000]
    raise ValueError("Поддерживаются TXT, Markdown, JSON, CSV, PDF и DOCX")
