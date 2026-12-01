"""Persistent, user-scoped data for employment interview training."""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from server.syllabus import track_syllabus


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class InterviewTrainingStore:
    def __init__(self, path: Path, tracks_path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock, self.db:
            self.db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS professions (
                    id TEXT PRIMARY KEY,
                    owner_id INTEGER,
                    track_id TEXT,
                    title TEXT NOT NULL,
                    details TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS interview_professions_owner ON professions(owner_id);
                CREATE TABLE IF NOT EXISTS profession_preferences (
                    user_id INTEGER NOT NULL,
                    profession_id TEXT NOT NULL,
                    details TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(user_id, profession_id)
                );
            """)
            self.db.execute("PRAGMA user_version = 1")
        self.sync_tracks(tracks_path)

    def sync_tracks(self, tracks_path: Path) -> None:
        tracks = json.loads(tracks_path.read_text(encoding="utf-8"))["tracks"]
        with self.lock, self.db:
            for track in tracks:
                book = track_syllabus(track["id"])
                details = {
                    "alternate_titles": [],
                    "search_queries": [track["title"]],
                    "excluded_words": [],
                    "specializations": [],
                    "region": "",
                    "grades": ["Intern", "Junior", "Junior+", "Middle", "Middle+", "Senior", "Lead"],
                    "book_id": book.id if book else "",
                    "decks": track.get("decks", []),
                    "sources": ["hh"],
                    "last_updated_at": None,
                }
                self.db.execute("""
                    INSERT INTO professions(id, owner_id, track_id, title, details, created_at, updated_at)
                    VALUES (?, NULL, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET title=excluded.title, details=excluded.details
                """, (f"track:{track['id']}", track["id"], track["title"],
                      json.dumps(details, ensure_ascii=False), utc_now(), utc_now()))

    @staticmethod
    def _decode(row: sqlite3.Row, preference: str | None = None) -> dict:
        details = json.loads(row["details"])
        if preference:
            details.update(json.loads(preference))
        return {"id": row["id"], "title": row["title"], "track_id": row["track_id"],
                "custom": row["owner_id"] is not None, "created_at": row["created_at"],
                "updated_at": row["updated_at"], **details}

    def list_professions(self, user_id: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute("""
                SELECT p.*, pref.details AS preference FROM professions p
                LEFT JOIN profession_preferences pref ON pref.profession_id=p.id AND pref.user_id=?
                WHERE p.owner_id IS NULL OR p.owner_id=?
                ORDER BY p.owner_id IS NOT NULL, p.title COLLATE NOCASE
            """, (user_id, user_id)).fetchall()
        return [self._decode(row, row["preference"]) for row in rows]

    def get_profession(self, user_id: int, profession_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("""
                SELECT p.*, pref.details AS preference FROM professions p
                LEFT JOIN profession_preferences pref ON pref.profession_id=p.id AND pref.user_id=?
                WHERE p.id=? AND (p.owner_id IS NULL OR p.owner_id=?)
            """, (user_id, profession_id, user_id)).fetchone()
        return self._decode(row, row["preference"]) if row else None

    def add_profession(self, user_id: int, title: str, details: dict) -> dict:
        profession_id = f"custom:{secrets.token_hex(12)}"
        timestamp = utc_now()
        with self.lock, self.db:
            self.db.execute("INSERT INTO professions VALUES (?, ?, NULL, ?, ?, ?, ?)",
                            (profession_id, user_id, title, json.dumps(details, ensure_ascii=False), timestamp, timestamp))
        return self.get_profession(user_id, profession_id)

    def update_profession(self, user_id: int, profession_id: str, title: str, details: dict) -> dict | None:
        existing = self.get_profession(user_id, profession_id)
        if existing is None:
            return None
        timestamp = utc_now()
        with self.lock, self.db:
            if existing["custom"]:
                self.db.execute("UPDATE professions SET title=?, details=?, updated_at=? WHERE id=? AND owner_id=?",
                                (title, json.dumps(details, ensure_ascii=False), timestamp, profession_id, user_id))
            else:
                # Built-in titles and links are shared; each user changes only search settings.
                self.db.execute("""
                    INSERT INTO profession_preferences VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id, profession_id) DO UPDATE SET
                    details=excluded.details, updated_at=excluded.updated_at
                """, (user_id, profession_id, json.dumps(details, ensure_ascii=False), timestamp))
        return self.get_profession(user_id, profession_id)

    def delete_profession(self, user_id: int, profession_id: str) -> bool:
        with self.lock, self.db:
            cursor = self.db.execute("DELETE FROM professions WHERE id=? AND owner_id=?", (profession_id, user_id))
        return cursor.rowcount > 0
