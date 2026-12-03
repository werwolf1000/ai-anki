"""Standalone technology books, profession links, and progress migration."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.progress import CardProgress, ProgressStore
from app.registry import DeckRegistry, deck_id_for_path
from decks.generate_technology_books import BOOKS, _legacy_build, build, syllabus_text
from server.book_decks import BookDecks
from server.bundled_books import bundled_article
from server.interview_plans import build_plan
from server.interview_scenarios import _track_cards
from server.interview_training_store import InterviewTrainingStore
from server.syllabus import get_syllabus, syllabus_for
from server.textbook import build_router
from server.tracks import TrackStore, build_router as tracks_router


ROOT = Path(__file__).resolve().parents[1]


class TechnologyBooksTest(unittest.TestCase):
    def test_every_technology_has_its_own_book_articles_and_cards(self):
        tracks = {item["id"]: item for item in json.loads((ROOT / "decks/tracks.json").read_text(encoding="utf-8"))["tracks"]}
        linked = {book for track in tracks.values() for book in track.get("supplement_books", [])}
        self.assertEqual(linked, {f"tech_{slug}" for slug in BOOKS})
        for slug in BOOKS:
            with self.subTest(slug=slug):
                sy = get_syllabus(f"tech_{slug}")
                self.assertIsNotNone(sy)
                self.assertEqual(syllabus_for("", "", [f"tech-{slug}.json"]).id, sy.id)
                self.assertEqual((ROOT / "decks/syllabus" / f"tech_{slug}.txt").read_text(encoding="utf-8"), syllabus_text(slug))
                deck = json.loads((ROOT / "decks" / f"tech-{slug}.json").read_text(encoding="utf-8"))
                self.assertEqual(deck, build(slug))
                self.assertGreaterEqual(len(sy.lesson_titles()), 2)
                self.assertEqual(set(sy.lesson_titles()), set(deck["articles"]))
                for topic in sy.lesson_titles():
                    self.assertGreater(len(bundled_article(ROOT, sy, topic)["content"]), 500)
                    cards = [card for card in deck["cards"] if card["topic"] == topic]
                    self.assertEqual([card["card_type"] for card in cards], ["text", "text", "live_code"])
                self.assertIsNone(bundled_article(ROOT, sy, "Несуществующая тема"))

    def test_book_is_visible_in_textbook_profession_and_interview_plan(self):
        with TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"AI_ANKI_SYLLABUS_DIR": str(Path(temp) / "syllabus")}):
                registry = DeckRegistry(Path(temp) / "registry.json", ROOT / "decks", Path(temp) / "decks")
                registry.load()
                knowledge = SimpleNamespace(stats=lambda: {}, articles_for_deck=lambda _key: set(),
                                            get_article=lambda _key, _topic: None)
                services = SimpleNamespace(root=ROOT, data_dir=Path(temp), registry=registry,
                                           load_deck=registry.load_deck, _deck_cache={}, _contexts={},
                                           knowledge=knowledge, config={}, pass_score=lambda _ctx: 75)
                services.books = BookDecks(services)
                sy = get_syllabus("tech_redis")
                services.books.build(sy)
                ids = services.books.deck_ids(sy)
                self.assertEqual(set(ids), {"qa", "live"})
                self.assertTrue(all(count == {"qa": 2, "live": 1}
                                    for count in services.books.lesson_counts(sy).values()))
                ctx = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False),
                                      dir=Path(temp), lock=RLock(),
                                      progress=ProgressStore(Path(temp) / "progress.json"))
                app = FastAPI()
                app.include_router(build_router(services, lambda: ctx))
                track_store = TrackStore(Path(temp) / "tracks.db")
                with patch("server.tracks.TrackStore", return_value=track_store):
                    app.include_router(tracks_router(services, lambda: ctx))
                client = TestClient(app)
                try:
                    track = client.get("/api/tracks/python").json()
                    redis_book = next(book for book in track["supplement_books"] if book["id"] == sy.id)
                    self.assertEqual(redis_book["decks"], ids)
                    self.assertIn("tech_drf", {book["id"] for book in track["supplement_books"]})
                    book = client.get(f"/api/textbook/{ids['qa']}")
                    self.assertEqual(book.status_code, 200)
                    self.assertTrue(all(topic["has_article"] for topic in book.json()["topics"]))
                    topic = sy.lesson_titles()[0]
                    article = client.post(f"/api/textbook/{ids['qa']}/article/stream", json={"topic": topic})
                    self.assertEqual(article.status_code, 200)
                    events = [json.loads(line) for line in article.text.splitlines()]
                    self.assertEqual(events[0]["model"], "Редакция AI Anki")
                    self.assertIn("Redis", events[1]["text"])

                    store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks/tracks.json")
                    try:
                        profession = store.get_profession(1, "track:python")
                        redis_book = next(book for book in profession["supplement_books"] if book["id"] == sy.id)
                        self.assertIn(topic, redis_book["topics"])
                        theory, practice = _track_cards(SimpleNamespace(root=ROOT), profession)
                        self.assertTrue(any(card.topic == topic for card in theory))
                        self.assertTrue(any(card.topic == topic for card in practice))
                        session = {"status": "completed", "goal_id": "goal", "profession_title": profession["title"],
                                   "report": {"competencies": [{"name": topic, "score": 30}]}}
                        plan = build_plan(services, session, profession, days=7, minutes_per_day=60)
                        task = next(task for task in plan["tasks"] if task["kind"] == "lesson")
                        self.assertEqual(task["book_id"], sy.id)
                        self.assertTrue(any(task["deck_id"] == ids["qa"] for task in plan["tasks"]
                                            if task["kind"] == "cards"))
                    finally:
                        store.db.close()
                finally:
                    track_store._db.close()

    def test_old_market_book_is_hidden_and_progress_migrates(self):
        with TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"AI_ANKI_SYLLABUS_DIR": str(Path(temp) / "syllabus")}):
                old_syllabus = Path(temp) / "syllabus/market_data.txt"
                old_syllabus.parent.mkdir()
                old_syllabus.write_text("title: Технологии из вакансий\nmatch: market-data\n# 1. Основы\nТема\n", encoding="utf-8")
                self.assertIsNone(get_syllabus("market_data"))
                custom = Path(temp) / "decks"
                custom.mkdir()
                old = _legacy_build("data")
                old_path = custom / "book-market_data.json"
                old_path.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
                registry = DeckRegistry(Path(temp) / "registry.json", ROOT / "decks", custom)
                registry.load()
                old_entry = registry.find_by_path(old_path)
                self.assertIsNotNone(old_entry)
                services = SimpleNamespace(root=ROOT, data_dir=Path(temp), registry=registry,
                                           load_deck=registry.load_deck, _deck_cache={}, _contexts={})
                books = BookDecks(services)
                sy = get_syllabus("tech_mysql")
                books.build(sy)
                ids = books.deck_ids(sy)
                card_id = next(c["id"] for c in build("mysql")["cards"] if c["card_type"] == "text")
                second_id = [c["id"] for c in build("mysql")["cards"] if c["card_type"] == "text"][1]
                progress = ProgressStore(Path(temp) / "progress.json")
                progress.data[old_entry.deck_id] = {card_id: CardProgress(card_id=card_id, attempts=3)}
                source_id = deck_id_for_path(ROOT / "decks/market-data.json", scope="builtin")
                progress.data[source_id] = {second_id: CardProgress(card_id=second_id, attempts=2)}
                self.assertIn(old_entry.deck_id, books.hidden())
                self.assertIn(old_entry.deck_id, books.state["migrations"][ids["qa"]])
                self.assertTrue(books.migrate_progress(progress))
                self.assertEqual(progress.data[ids["qa"]][card_id].attempts, 3)
                self.assertEqual(progress.data[ids["qa"]][second_id].attempts, 2)

    def test_all_books_build_separate_question_and_practice_decks(self):
        with TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"AI_ANKI_SYLLABUS_DIR": str(Path(temp) / "syllabus")}):
                registry = DeckRegistry(Path(temp) / "registry.json", ROOT / "decks", Path(temp) / "decks")
                registry.load()
                services = SimpleNamespace(root=ROOT, data_dir=Path(temp), registry=registry,
                                           load_deck=registry.load_deck, _deck_cache={}, _contexts={})
                books = BookDecks(services)
                for slug in BOOKS:
                    with self.subTest(slug=slug):
                        sy = get_syllabus(f"tech_{slug}")
                        books.build(sy)
                        qa_path, live_path = books.paths(sy)
                        self.assertEqual(len(books._read(qa_path)["cards"]), 4)
                        self.assertEqual(len(books._read(live_path)["cards"]), 2)
                        self.assertEqual(set(books.deck_ids(sy)), {"qa", "live"})
