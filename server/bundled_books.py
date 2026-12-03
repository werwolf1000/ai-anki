"""Authored articles bundled with standalone technology textbooks."""
from __future__ import annotations

import json
from pathlib import Path

from server.syllabus import Syllabus


def bundled_article(root: Path, syllabus: Syllabus | None, topic: str) -> dict | None:
    """Return an authored article for a declared technology lesson."""
    if syllabus is None or not syllabus.id.startswith("tech_") or topic not in syllabus.lesson_titles():
        return None
    path = root / "decks" / f"tech-{syllabus.id.removeprefix('tech_')}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    content = payload.get("articles", {}).get(topic)
    if not isinstance(content, str) or not content.strip():
        return None
    return {"deck_id": syllabus.key, "topic": topic, "content": content,
            "sources": [], "model": "Редакция AI Anki", "created_at": ""}
