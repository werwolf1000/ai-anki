"""Persistent, user-scoped data for employment interview training."""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from server.interview_scenarios import SESSION_GOAL_FIELDS
from server.job_market import title_matches_profession
from server.syllabus import get_syllabus, track_syllabus

SEED_COMPANIES = ("Яндекс", "Ozon", "Т-Банк", "VK", "Avito")
SEED_COMPANY_IDS = {f"company:{name.casefold()}" for name in SEED_COMPANIES}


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
                CREATE TABLE IF NOT EXISTS market_vacancies (
                    user_id INTEGER NOT NULL,
                    profession_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    PRIMARY KEY(user_id, profession_id, source, external_id)
                );
                CREATE INDEX IF NOT EXISTS market_vacancies_profession
                    ON market_vacancies(user_id, profession_id, fetched_at);
                CREATE TABLE IF NOT EXISTS market_refreshes (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    profession_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    found_count INTEGER NOT NULL DEFAULT 0,
                    imported_count INTEGER NOT NULL DEFAULT 0,
                    processed_count INTEGER NOT NULL DEFAULT 0,
                    target_count INTEGER NOT NULL DEFAULT 0,
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS market_refreshes_profession
                    ON market_refreshes(user_id, profession_id, started_at);
                CREATE TABLE IF NOT EXISTS interview_market_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    enabled INTEGER NOT NULL,
                    refresh_hours INTEGER NOT NULL,
                    max_vacancies INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS interview_ai_settings (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    scenario_provider TEXT NOT NULL DEFAULT '',
                    evaluation_provider TEXT NOT NULL DEFAULT '',
                    market_provider TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS interview_scoring_settings (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    hr_weight INTEGER NOT NULL DEFAULT 1,
                    technical_weight INTEGER NOT NULL DEFAULT 1,
                    practice_weight INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS career_goals (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    profession_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS career_goals_owner ON career_goals(user_id, updated_at);
                CREATE TABLE IF NOT EXISTS training_sessions (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    goal_id TEXT NOT NULL,
                    document TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS training_sessions_owner
                    ON training_sessions(user_id, updated_at);
                CREATE TABLE IF NOT EXISTS training_code_runs (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    session_id TEXT NOT NULL,
                    question_index INTEGER NOT NULL,
                    code TEXT NOT NULL,
                    remote_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS training_code_runs_owner
                    ON training_code_runs(user_id, session_id, question_index, created_at);
                CREATE TABLE IF NOT EXISTS interview_companies (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    profile TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS interview_questions (
                    id TEXT PRIMARY KEY,
                    owner_id INTEGER,
                    profession_id TEXT NOT NULL,
                    company_name TEXT NOT NULL,
                    grade TEXT NOT NULL,
                    section TEXT NOT NULL,
                    language TEXT NOT NULL,
                    question TEXT NOT NULL,
                    reference TEXT NOT NULL,
                    source_kind TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    license TEXT NOT NULL,
                    checks TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS interview_questions_lookup
                    ON interview_questions(profession_id, owner_id, company_name, grade);
                CREATE TABLE IF NOT EXISTS training_plans (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    session_id TEXT NOT NULL,
                    document TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(user_id, session_id)
                );
                CREATE INDEX IF NOT EXISTS training_plans_owner ON training_plans(user_id, updated_at);
                CREATE TABLE IF NOT EXISTS hh_oauth_config (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    client_id TEXT NOT NULL DEFAULT '',
                    client_secret TEXT NOT NULL DEFAULT '',
                    redirect_uri TEXT NOT NULL DEFAULT '',
                    user_agent TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS hh_oauth_pending (
                    state_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    verifier TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hh_oauth_tokens (
                    user_id INTEGER PRIMARY KEY,
                    access_token TEXT NOT NULL,
                    refresh_token TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
            """)
            refresh_columns = {row["name"] for row in self.db.execute("PRAGMA table_info(market_refreshes)")}
            if "processed_count" not in refresh_columns:
                self.db.execute("ALTER TABLE market_refreshes ADD COLUMN processed_count INTEGER NOT NULL DEFAULT 0")
            if "target_count" not in refresh_columns:
                self.db.execute("ALTER TABLE market_refreshes ADD COLUMN target_count INTEGER NOT NULL DEFAULT 0")
            question_columns = {row["name"] for row in self.db.execute("PRAGMA table_info(interview_questions)")}
            if "checks" not in question_columns:
                self.db.execute("ALTER TABLE interview_questions ADD COLUMN checks TEXT NOT NULL DEFAULT ''")
            self.db.execute("""INSERT OR IGNORE INTO interview_market_settings VALUES (1, 1, 24, 40)""")
            self.db.execute("""INSERT OR IGNORE INTO interview_ai_settings(id) VALUES (1)""")
            self.db.execute("""INSERT OR IGNORE INTO interview_scoring_settings(id) VALUES (1)""")
            self.db.execute("""INSERT OR IGNORE INTO hh_oauth_config(id) VALUES (1)""")
            self.db.execute("""UPDATE market_refreshes SET status='failed', finished_at=?,
                error='Обновление прервано перезапуском сервера' WHERE status='running'""", (utc_now(),))
            for name in SEED_COMPANIES:
                self.db.execute("""INSERT OR IGNORE INTO interview_companies VALUES (?,?,?,?,?)""",
                                (f"company:{name.casefold()}", name,
                                 json.dumps({"stages": [], "technologies": [], "locations": [],
                                             "source_url": "", "source_kind": "not_provided", "verified_at": None},
                                            ensure_ascii=False), utc_now(), utc_now()))
            # Older sessions copied the entire career goal, including the resume.
            # Keep only fields used for reports and comparisons in persisted snapshots.
            if self.db.execute("PRAGMA user_version").fetchone()[0] < 8:
                for row in self.db.execute("SELECT id, document FROM training_sessions").fetchall():
                    document = json.loads(row["document"])
                    goal = document.get("goal")
                    if isinstance(goal, dict) and set(goal) - set(SESSION_GOAL_FIELDS):
                        document["goal"] = {key: goal.get(key) for key in SESSION_GOAL_FIELDS}
                        self.db.execute("""UPDATE training_sessions SET document=?, revision=revision+1
                            WHERE id=?""", (json.dumps(document, ensure_ascii=False), row["id"]))
            self.db.execute("PRAGMA user_version = 13")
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
                    "supplement_books": [{"id": sy.id, "title": sy.title, "topics": sy.lesson_titles()}
                                         for book_id in track.get("supplement_books", [])
                                         if (sy := get_syllabus(book_id))],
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
            if cursor.rowcount:
                self.db.execute("DELETE FROM market_vacancies WHERE user_id=? AND profession_id=?", (user_id, profession_id))
                self.db.execute("DELETE FROM market_refreshes WHERE user_id=? AND profession_id=?", (user_id, profession_id))
                self.db.execute("""DELETE FROM training_sessions WHERE user_id=? AND goal_id IN
                    (SELECT id FROM career_goals WHERE user_id=? AND profession_id=?)""",
                    (user_id, user_id, profession_id))
                self.db.execute("""DELETE FROM training_plans WHERE user_id=? AND session_id NOT IN
                    (SELECT id FROM training_sessions WHERE user_id=?)""", (user_id, user_id))
                self.db.execute("""DELETE FROM training_code_runs WHERE user_id=? AND session_id NOT IN
                    (SELECT id FROM training_sessions WHERE user_id=?)""", (user_id, user_id))
                self.db.execute("DELETE FROM career_goals WHERE user_id=? AND profession_id=?", (user_id, profession_id))
                self.db.execute("DELETE FROM interview_questions WHERE owner_id=? AND profession_id=?",
                                (user_id, profession_id))
        return cursor.rowcount > 0

    def vacancies(self, user_id: int, profession_id: str) -> list[dict]:
        if self.get_profession(user_id, profession_id) is None:
            return []
        with self.lock:
            rows = self.db.execute("""SELECT payload FROM market_vacancies
                WHERE user_id=? AND profession_id=? ORDER BY fetched_at DESC LIMIT 500""",
                (user_id, profession_id)).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def vacancy(self, user_id: int, profession_id: str, external_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("""SELECT payload FROM market_vacancies WHERE user_id=?
                AND profession_id=? AND source='hh' AND external_id=?""",
                (user_id, profession_id, external_id)).fetchone()
        return json.loads(row["payload"]) if row else None

    def save_vacancy_analysis(self, user_id: int, profession_id: str, external_id: str,
                              original: dict, analysis: dict) -> bool:
        with self.lock, self.db:
            current = self.vacancy(user_id, profession_id, external_id)
            fields = ("description", "requirements", "responsibilities")
            if current is None or any(current.get(key) != original.get(key) for key in fields):
                return False
            current["ai_analysis"] = analysis
            cursor = self.db.execute("""UPDATE market_vacancies SET payload=? WHERE user_id=?
                AND profession_id=? AND source='hh' AND external_id=?""",
                (json.dumps(current, ensure_ascii=False), user_id, profession_id, external_id))
        return cursor.rowcount == 1

    def last_refresh(self, user_id: int, profession_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("""SELECT * FROM market_refreshes WHERE user_id=? AND profession_id=?
                ORDER BY started_at DESC LIMIT 1""", (user_id, profession_id)).fetchone()
        return dict(row) if row else None

    def last_success(self, user_id: int, profession_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("""SELECT * FROM market_refreshes WHERE user_id=? AND profession_id=?
                AND status='complete' ORDER BY started_at DESC LIMIT 1""", (user_id, profession_id)).fetchone()
        return dict(row) if row else None

    def begin_refresh(self, user_id: int, profession_id: str, source: str, target_count: int = 0) -> str:
        refresh_id = secrets.token_hex(12)
        with self.lock, self.db:
            self.db.execute("""INSERT INTO market_refreshes
                (id,user_id,profession_id,source,status,started_at,target_count) VALUES (?,?,?,?,?,?,?)""",
                (refresh_id, user_id, profession_id, source, "running", utc_now(), target_count))
        return refresh_id

    def refresh_status(self, refresh_id: str) -> str | None:
        with self.lock:
            row = self.db.execute("SELECT status FROM market_refreshes WHERE id=?", (refresh_id,)).fetchone()
        return row["status"] if row else None

    def progress_refresh(self, refresh_id: str, processed_count: int, target_count: int) -> None:
        with self.lock, self.db:
            self.db.execute("""UPDATE market_refreshes SET processed_count=?, target_count=?
                WHERE id=? AND status='running'""", (processed_count, target_count, refresh_id))

    def cancel_refresh(self, user_id: int, profession_id: str, refresh_id: str) -> bool:
        with self.lock, self.db:
            cursor = self.db.execute("""UPDATE market_refreshes SET status='cancelled', finished_at=?
                WHERE id=? AND user_id=? AND profession_id=? AND status='running'""",
                (utc_now(), refresh_id, user_id, profession_id))
        return cursor.rowcount == 1

    def complete_refresh(self, refresh_id: str, user_id: int, profession_id: str,
                         vacancies: list[dict], found_count: int) -> None:
        timestamp = utc_now()
        with self.lock, self.db:
            if self.refresh_status(refresh_id) != "running":
                return
            for vacancy in vacancies:
                existing = self.vacancy(user_id, profession_id, vacancy["external_id"])
                if existing and all(existing.get(key) == vacancy.get(key)
                                    for key in ("description", "requirements", "responsibilities")):
                    if existing.get("ai_analysis"):
                        vacancy["ai_analysis"] = existing["ai_analysis"]
                self.db.execute("""INSERT INTO market_vacancies VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(user_id, profession_id, source, external_id) DO UPDATE SET
                    payload=excluded.payload, fetched_at=excluded.fetched_at""",
                    (user_id, profession_id, vacancy["source"], vacancy["external_id"],
                     json.dumps(vacancy, ensure_ascii=False), timestamp, timestamp))
            profession = self.get_profession(user_id, profession_id)
            if profession:
                rows = self.db.execute("""SELECT external_id, payload FROM market_vacancies
                    WHERE user_id=? AND profession_id=? AND source='hh'""", (user_id, profession_id)).fetchall()
                for row in rows:
                    title = json.loads(row["payload"]).get("title") or ""
                    if not title_matches_profession(title, profession["title"]):
                        self.db.execute("""DELETE FROM market_vacancies WHERE user_id=?
                            AND profession_id=? AND source='hh' AND external_id=?""",
                            (user_id, profession_id, row["external_id"]))
            self.db.execute("""UPDATE market_refreshes SET status='complete', finished_at=?,
                found_count=?, imported_count=? WHERE id=?""",
                (timestamp, found_count, len(vacancies), refresh_id))

    def fail_refresh(self, refresh_id: str, message: str) -> None:
        with self.lock, self.db:
            self.db.execute("""UPDATE market_refreshes SET status='failed', finished_at=?, error=?
                WHERE id=? AND status='running'""",
                            (utc_now(), message[:500], refresh_id))

    def hh_oauth_config(self) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM hh_oauth_config WHERE id=1").fetchone()
        return dict(row)

    def save_hh_user_agent(self, value: str) -> str:
        with self.lock, self.db:
            self.db.execute("UPDATE hh_oauth_config SET user_agent=? WHERE id=1", (value,))
        return value

    def save_hh_oauth_config(self, *, client_id: str, client_secret: str,
                             redirect_uri: str, user_agent: str) -> dict:
        with self.lock, self.db:
            old = self.db.execute("SELECT * FROM hh_oauth_config WHERE id=1").fetchone()
            secret = client_secret or old["client_secret"]
            if (client_id, secret, redirect_uri) != (old["client_id"], old["client_secret"], old["redirect_uri"]):
                self.db.execute("DELETE FROM hh_oauth_pending")
                self.db.execute("DELETE FROM hh_oauth_tokens")
            self.db.execute("""UPDATE hh_oauth_config SET client_id=?, client_secret=?,
                redirect_uri=?, user_agent=? WHERE id=1""",
                (client_id, secret, redirect_uri, user_agent))
        return self.hh_oauth_config()

    def create_hh_oauth_state(self, user_id: int, verifier: str, redirect_uri: str,
                              expires_at: str) -> str:
        state = secrets.token_urlsafe(32)
        digest = hashlib.sha256(state.encode()).hexdigest()
        with self.lock, self.db:
            self.db.execute("DELETE FROM hh_oauth_pending WHERE user_id=? OR expires_at<?",
                            (user_id, utc_now()))
            self.db.execute("INSERT INTO hh_oauth_pending VALUES (?,?,?,?,?)",
                            (digest, user_id, verifier, redirect_uri, expires_at))
        return state

    def consume_hh_oauth_state(self, state: str) -> dict | None:
        digest = hashlib.sha256(state.encode()).hexdigest()
        with self.lock, self.db:
            row = self.db.execute("SELECT * FROM hh_oauth_pending WHERE state_hash=?", (digest,)).fetchone()
            self.db.execute("DELETE FROM hh_oauth_pending WHERE state_hash=?", (digest,))
        return dict(row) if row and row["expires_at"] > utc_now() else None

    def hh_token(self, user_id: int) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM hh_oauth_tokens WHERE user_id=?", (user_id,)).fetchone()
        return dict(row) if row else None

    def save_hh_token(self, user_id: int, *, access_token: str, refresh_token: str,
                      expires_at: str) -> None:
        with self.lock, self.db:
            self.db.execute("""INSERT INTO hh_oauth_tokens VALUES (?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET access_token=excluded.access_token,
                refresh_token=excluded.refresh_token, expires_at=excluded.expires_at""",
                (user_id, access_token, refresh_token, expires_at))

    def delete_hh_token(self, user_id: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM hh_oauth_tokens WHERE user_id=?", (user_id,))
            self.db.execute("DELETE FROM hh_oauth_pending WHERE user_id=?", (user_id,))

    def market_settings(self) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM interview_market_settings WHERE id=1").fetchone()
        return {"enabled": bool(row["enabled"]), "refresh_hours": row["refresh_hours"],
                "max_vacancies": row["max_vacancies"]}

    def save_market_settings(self, *, enabled: bool, refresh_hours: int, max_vacancies: int) -> dict:
        with self.lock, self.db:
            self.db.execute("""UPDATE interview_market_settings SET enabled=?, refresh_hours=?,
                max_vacancies=? WHERE id=1""", (int(enabled), refresh_hours, max_vacancies))
        return self.market_settings()

    def ai_settings(self) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM interview_ai_settings WHERE id=1").fetchone()
        return {key: row[key] for key in ("scenario_provider", "evaluation_provider", "market_provider")}

    def save_ai_settings(self, *, scenario_provider: str, evaluation_provider: str,
                         market_provider: str) -> dict:
        with self.lock, self.db:
            self.db.execute("""UPDATE interview_ai_settings SET scenario_provider=?,
                evaluation_provider=?, market_provider=? WHERE id=1""",
                (scenario_provider, evaluation_provider, market_provider))
        return self.ai_settings()

    def scoring_settings(self) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM interview_scoring_settings WHERE id=1").fetchone()
        return {key: row[key] for key in ("hr_weight", "technical_weight", "practice_weight")}

    def save_scoring_settings(self, *, hr_weight: int, technical_weight: int,
                              practice_weight: int) -> dict:
        with self.lock, self.db:
            self.db.execute("""UPDATE interview_scoring_settings SET hr_weight=?, technical_weight=?,
                practice_weight=? WHERE id=1""", (hr_weight, technical_weight, practice_weight))
        return self.scoring_settings()

    @staticmethod
    def _goal(row: sqlite3.Row) -> dict:
        return {"id": row["id"], "profession_id": row["profession_id"],
                "created_at": row["created_at"], "updated_at": row["updated_at"],
                **json.loads(row["payload"])}

    def goals(self, user_id: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM career_goals WHERE user_id=? ORDER BY updated_at DESC",
                                   (user_id,)).fetchall()
        return [self._goal(row) for row in rows]

    def goal(self, user_id: int, goal_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM career_goals WHERE id=? AND user_id=?",
                                  (goal_id, user_id)).fetchone()
        return self._goal(row) if row else None

    def add_goal(self, user_id: int, profession_id: str, payload: dict) -> dict:
        if self.get_profession(user_id, profession_id) is None:
            raise ValueError("Профессия не найдена")
        goal_id, timestamp = secrets.token_hex(12), utc_now()
        with self.lock, self.db:
            self.db.execute("INSERT INTO career_goals VALUES (?,?,?,?,?,?)",
                            (goal_id, user_id, profession_id, json.dumps(payload, ensure_ascii=False), timestamp, timestamp))
        return self.goal(user_id, goal_id)

    def update_goal(self, user_id: int, goal_id: str, profession_id: str, payload: dict) -> dict | None:
        if self.get_profession(user_id, profession_id) is None:
            raise ValueError("Профессия не найдена")
        with self.lock, self.db:
            cursor = self.db.execute("""UPDATE career_goals SET profession_id=?, payload=?, updated_at=?
                WHERE id=? AND user_id=?""", (profession_id, json.dumps(payload, ensure_ascii=False),
                                              utc_now(), goal_id, user_id))
        return self.goal(user_id, goal_id) if cursor.rowcount else None

    def delete_goal(self, user_id: int, goal_id: str) -> bool:
        with self.lock, self.db:
            self.db.execute("""DELETE FROM training_plans WHERE user_id=? AND session_id IN
                (SELECT id FROM training_sessions WHERE user_id=? AND goal_id=?)""", (user_id, user_id, goal_id))
            self.db.execute("""DELETE FROM training_code_runs WHERE user_id=? AND session_id IN
                (SELECT id FROM training_sessions WHERE user_id=? AND goal_id=?)""", (user_id, user_id, goal_id))
            self.db.execute("DELETE FROM training_sessions WHERE user_id=? AND goal_id=?", (user_id, goal_id))
            cursor = self.db.execute("DELETE FROM career_goals WHERE id=? AND user_id=?", (goal_id, user_id))
        return cursor.rowcount > 0

    @staticmethod
    def _session(row: sqlite3.Row) -> dict:
        return {"id": row["id"], "goal_id": row["goal_id"], "revision": row["revision"],
                "started_at": row["started_at"], "updated_at": row["updated_at"],
                **json.loads(row["document"])}

    def add_session(self, user_id: int, goal_id: str, document: dict) -> dict:
        if self.goal(user_id, goal_id) is None:
            raise ValueError("Карьерная цель не найдена")
        session_id, timestamp = secrets.token_hex(16), utc_now()
        with self.lock, self.db:
            self.db.execute("INSERT INTO training_sessions VALUES (?,?,?,?,?,?,?,?)",
                            (session_id, user_id, goal_id, json.dumps(document, ensure_ascii=False),
                             0, document["status"], timestamp, timestamp))
        return self.session(user_id, session_id)

    def session(self, user_id: int, session_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM training_sessions WHERE user_id=? AND id=?",
                                  (user_id, session_id)).fetchone()
        return self._session(row) if row else None

    def sessions(self, user_id: int, limit: int = 100) -> list[dict]:
        with self.lock:
            rows = self.db.execute("""SELECT * FROM training_sessions WHERE user_id=?
                ORDER BY updated_at DESC LIMIT ?""", (user_id, limit)).fetchall()
        return [self._session(row) for row in rows]

    def save_session(self, user_id: int, session_id: str, revision: int, document: dict) -> bool:
        with self.lock, self.db:
            cursor = self.db.execute("""UPDATE training_sessions SET document=?, revision=revision+1,
                status=?, updated_at=? WHERE user_id=? AND id=? AND revision=?""",
                (json.dumps(document, ensure_ascii=False), document["status"], utc_now(),
                 user_id, session_id, revision))
        return cursor.rowcount == 1

    def delete_session(self, user_id: int, session_id: str) -> bool:
        with self.lock, self.db:
            self.db.execute("DELETE FROM training_plans WHERE user_id=? AND session_id=?", (user_id, session_id))
            self.db.execute("DELETE FROM training_code_runs WHERE user_id=? AND session_id=?", (user_id, session_id))
            cursor = self.db.execute("DELETE FROM training_sessions WHERE user_id=? AND id=?",
                                     (user_id, session_id))
        return cursor.rowcount == 1

    @staticmethod
    def _run(row: sqlite3.Row) -> dict:
        return {"id": row["id"], "session_id": row["session_id"], "question_index": row["question_index"],
                "code": row["code"], "remote_id": row["remote_id"], "status": row["status"],
                "result": json.loads(row["result"]), "created_at": row["created_at"],
                "updated_at": row["updated_at"]}

    def add_code_run(self, user_id: int, session_id: str, question_index: int, code: str,
                     remote_id: str) -> dict:
        if self.session(user_id, session_id) is None:
            raise ValueError("Собеседование не найдено")
        run_id, timestamp = secrets.token_hex(16), utc_now()
        with self.lock, self.db:
            self.db.execute("INSERT INTO training_code_runs VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (run_id, user_id, session_id, question_index, code, remote_id, "queued",
                             json.dumps({"status": "queued"}), timestamp, timestamp))
        return self.code_run(user_id, run_id)

    def code_run(self, user_id: int, run_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM training_code_runs WHERE user_id=? AND id=?",
                                  (user_id, run_id)).fetchone()
        return self._run(row) if row else None

    def latest_code_run(self, user_id: int, session_id: str, question_index: int) -> dict | None:
        with self.lock:
            row = self.db.execute("""SELECT * FROM training_code_runs WHERE user_id=? AND session_id=?
                AND question_index=? ORDER BY created_at DESC, rowid DESC LIMIT 1""",
                (user_id, session_id, question_index)).fetchone()
        return self._run(row) if row else None

    def update_code_run(self, user_id: int, run_id: str, result: dict) -> dict | None:
        with self.lock, self.db:
            cursor = self.db.execute("""UPDATE training_code_runs SET status=?, result=?, updated_at=?
                WHERE user_id=? AND id=?""", (result.get("status", "failed"), json.dumps(result, ensure_ascii=False),
                                                utc_now(), user_id, run_id))
        return self.code_run(user_id, run_id) if cursor.rowcount else None

    @staticmethod
    def _company(row: sqlite3.Row) -> dict:
        return {"id": row["id"], "name": row["name"], "created_at": row["created_at"],
                "updated_at": row["updated_at"], "builtin": row["id"] in SEED_COMPANY_IDS,
                **json.loads(row["profile"])}

    def companies(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM interview_companies ORDER BY name COLLATE NOCASE").fetchall()
        return [self._company(row) for row in rows]

    def company(self, company_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM interview_companies WHERE id=?", (company_id,)).fetchone()
        return self._company(row) if row else None

    def add_company(self, name: str, profile: dict) -> dict:
        company_id, timestamp = f"company:{secrets.token_hex(12)}", utc_now()
        with self.lock, self.db:
            self.db.execute("INSERT INTO interview_companies VALUES (?,?,?,?,?)",
                            (company_id, name, json.dumps(profile, ensure_ascii=False), timestamp, timestamp))
        return self.company(company_id)

    def update_company(self, company_id: str, name: str, profile: dict) -> dict | None:
        with self.lock, self.db:
            cursor = self.db.execute("""UPDATE interview_companies SET name=?, profile=?, updated_at=?
                WHERE id=?""", (name, json.dumps(profile, ensure_ascii=False), utc_now(), company_id))
        return self.company(company_id) if cursor.rowcount else None

    def delete_company(self, company_id: str) -> bool:
        if company_id in SEED_COMPANY_IDS:
            return False
        with self.lock, self.db:
            cursor = self.db.execute("DELETE FROM interview_companies WHERE id=?", (company_id,))
        return cursor.rowcount == 1

    @staticmethod
    def _question(row: sqlite3.Row, include_checks: bool = False) -> dict:
        result = dict(row) | {"shared": row["owner_id"] is None}
        if not include_checks:
            result.pop("checks", None)
            if row["owner_id"] is None:
                result["reference"] = None
        return result

    def questions(self, user_id: int, profession_id: str | None = None,
                  *, include_checks: bool = False, is_admin: bool = False) -> list[dict]:
        query = "SELECT * FROM interview_questions WHERE (owner_id IS NULL OR owner_id=?)"
        args: list = [user_id]
        if profession_id:
            query += " AND profession_id=?"
            args.append(profession_id)
        with self.lock:
            rows = self.db.execute(query + " ORDER BY created_at DESC LIMIT 500", args).fetchall()
        return [self._question(row, include_checks or row["owner_id"] == user_id or
                               (is_admin and row["owner_id"] is None)) for row in rows]

    def question(self, user_id: int, question_id: str, *, is_admin: bool = False) -> dict | None:
        with self.lock:
            row = self.db.execute("""SELECT * FROM interview_questions WHERE id=?
                AND (owner_id IS NULL OR owner_id=?)""", (question_id, user_id)).fetchone()
        return self._question(row, row["owner_id"] == user_id or is_admin) if row else None

    def add_question(self, owner_id: int | None, data: dict) -> dict:
        question_id, timestamp = secrets.token_hex(16), utc_now()
        with self.lock, self.db:
            self.db.execute("""INSERT INTO interview_questions
                (id,owner_id,profession_id,company_name,grade,section,language,question,reference,
                 source_kind,source_url,license,checks,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (question_id, owner_id, data["profession_id"], data["company_name"], data["grade"],
                             data["section"], data["language"], data["question"], data["reference"], data["source_kind"],
                             data["source_url"], data["license"], data.get("checks", ""), timestamp, timestamp))
        return self.question(owner_id or 0, question_id)

    def import_questions(self, user_id: int, profession_id: str, rows: list[dict]) -> tuple[int, int]:
        """Insert private questions atomically, skipping exact normalized duplicates."""
        created = skipped = 0
        timestamp = utc_now()
        with self.lock, self.db:
            existing = {" ".join(row[0].casefold().split()) for row in self.db.execute("""
                SELECT question FROM interview_questions WHERE profession_id=?
                AND (owner_id=? OR owner_id IS NULL)""", (profession_id, user_id))}
            for data in rows:
                key = " ".join(data["question"].casefold().split())
                if key in existing:
                    skipped += 1
                    continue
                existing.add(key)
                self.db.execute("""INSERT INTO interview_questions
                    (id,owner_id,profession_id,company_name,grade,section,language,question,reference,
                     source_kind,source_url,license,checks,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (secrets.token_hex(16), user_id, profession_id, data["company_name"], data["grade"],
                                 data["section"], data["language"], data["question"], data["reference"],
                                 data["source_kind"], data["source_url"], data["license"],
                                 data.get("checks", ""), timestamp, timestamp))
                created += 1
        return created, skipped

    def update_question(self, user_id: int, question_id: str, is_admin: bool, data: dict) -> dict | None:
        with self.lock, self.db:
            cursor = self.db.execute("""UPDATE interview_questions SET company_name=?, grade=?, section=?,
                language=?, question=?, reference=?, source_kind=?, source_url=?, license=?, checks=?, updated_at=?
                WHERE id=? AND profession_id=? AND (owner_id=? OR (owner_id IS NULL AND ?))""",
                (data["company_name"], data["grade"], data["section"], data["language"], data["question"],
                 data["reference"], data["source_kind"], data["source_url"], data["license"],
                 data.get("checks", ""), utc_now(),
                 question_id, data["profession_id"], user_id, int(is_admin)))
        return self.question(user_id, question_id, is_admin=is_admin) if cursor.rowcount else None

    def delete_question(self, user_id: int, question_id: str, is_admin: bool) -> bool:
        with self.lock, self.db:
            cursor = self.db.execute("""DELETE FROM interview_questions WHERE id=?
                AND (owner_id=? OR (owner_id IS NULL AND ?))""", (question_id, user_id, int(is_admin)))
        return cursor.rowcount == 1

    @staticmethod
    def _plan(row: sqlite3.Row) -> dict:
        return {"id": row["id"], "session_id": row["session_id"], "revision": row["revision"],
                "created_at": row["created_at"], "updated_at": row["updated_at"],
                **json.loads(row["document"])}

    def plans(self, user_id: int) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM training_plans WHERE user_id=? ORDER BY updated_at DESC",
                                   (user_id,)).fetchall()
        return [self._plan(row) for row in rows]

    def plan(self, user_id: int, plan_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM training_plans WHERE id=? AND user_id=?",
                                  (plan_id, user_id)).fetchone()
        return self._plan(row) if row else None

    def plan_for_session(self, user_id: int, session_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM training_plans WHERE session_id=? AND user_id=?",
                                  (session_id, user_id)).fetchone()
        return self._plan(row) if row else None

    def add_plan(self, user_id: int, session_id: str, document: dict) -> dict:
        session = self.session(user_id, session_id)
        if session is None or session["status"] != "completed":
            raise ValueError("Нужно завершённое собеседование")
        existing = self.plan_for_session(user_id, session_id)
        if existing:
            return existing
        plan_id, timestamp = secrets.token_hex(16), utc_now()
        with self.lock, self.db:
            self.db.execute("INSERT INTO training_plans VALUES (?,?,?,?,?,?,?)",
                            (plan_id, user_id, session_id, json.dumps(document, ensure_ascii=False), 0,
                             timestamp, timestamp))
        return self.plan(user_id, plan_id)

    def save_plan(self, user_id: int, plan_id: str, revision: int, document: dict) -> bool:
        with self.lock, self.db:
            cursor = self.db.execute("""UPDATE training_plans SET document=?, revision=revision+1,
                updated_at=? WHERE user_id=? AND id=? AND revision=?""",
                (json.dumps(document, ensure_ascii=False), utc_now(), user_id, plan_id, revision))
        return cursor.rowcount == 1

    def delete_plan(self, user_id: int, plan_id: str) -> bool:
        with self.lock, self.db:
            cursor = self.db.execute("DELETE FROM training_plans WHERE id=? AND user_id=?", (plan_id, user_id))
        return cursor.rowcount == 1
