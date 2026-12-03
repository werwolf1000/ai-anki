"""Vacancy-derived supplements stay linked to books, decks, and professions."""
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

from app.registry import DeckRegistry, deck_id_for_path
from app.progress import ProgressStore
from decks.generate_market_guides import GUIDES, build
from server.book_decks import BookDecks
from server.interview_plans import build_plan
from server.interview_scenarios import _track_cards
from server.interview_training_store import InterviewTrainingStore
from server.market_guides import bundled_article
from server.syllabus import get_syllabus, syllabus_for
from server.textbook import build_router
from server.tracks import TrackStore, build_router as tracks_router


ROOT = Path(__file__).resolve().parents[1]


class MarketGuidesTest(unittest.TestCase):
    def test_each_saved_gap_has_a_book_article_and_separate_deck_cards(self):
        tracks = {item["id"]: item for item in json.loads((ROOT / "decks/tracks.json").read_text(encoding="utf-8"))["tracks"]}
        for slug in GUIDES:
            with self.subTest(slug=slug):
                syllabus = get_syllabus(f"market_{slug}")
                self.assertIsNotNone(syllabus)
                linked = ["php", "python", "nodejs", "go", "devops"] if slug == "data" else [slug]
                self.assertTrue(all(syllabus.id in tracks[track]["supplement_books"] for track in linked))
                self.assertEqual(syllabus_for("", "", [f"market-{slug}.json"]).id, syllabus.id)
                deck = json.loads((ROOT / "decks" / f"market-{slug}.json").read_text(encoding="utf-8"))
                self.assertEqual(deck, build(slug))
                self.assertEqual(set(syllabus.lesson_titles()), set(deck["articles"]))
                for topic in syllabus.lesson_titles():
                    self.assertGreater(len(bundled_article(ROOT, syllabus, topic)["content"]), 500)
                    cards = [card for card in deck["cards"] if card["topic"] == topic]
                    self.assertEqual(len(cards), 3)
                    self.assertEqual([card["card_type"] for card in cards], ["text", "text", "live_code"])
                self.assertIsNone(bundled_article(ROOT, syllabus, "Несуществующая тема"))

    def test_python_supplement_is_visible_in_textbook_and_interview_plan(self):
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
                sy = get_syllabus("market_python")
                services.books.build(sy)
                ids = services.books.deck_ids(sy)
                self.assertEqual(set(ids), {"qa", "live"})
                self.assertTrue(all(count["qa"] == 2 and count["live"] == 1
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
                track = client.get("/api/tracks/python").json()
                python_book = next(book for book in track["supplement_books"] if book["id"] == "market_python")
                self.assertEqual(python_book["decks"], ids)
                self.assertIn("market_data", {book["id"] for book in track["supplement_books"]})
                book = client.get(f"/api/textbook/{ids['qa']}")
                self.assertEqual(book.status_code, 200)
                self.assertTrue(all(topic["has_article"] for topic in book.json()["topics"]))
                topic = sy.lesson_titles()[0]
                article = client.post(f"/api/textbook/{ids['qa']}/article/stream", json={"topic": topic})
                self.assertEqual(article.status_code, 200)
                events = [json.loads(line) for line in article.text.splitlines()]
                self.assertEqual(events[0]["model"], "Редакция AI Anki")
                self.assertIn("Redis", events[1]["text"])

                store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks" / "tracks.json")
                try:
                    profession = store.get_profession(1, "track:python")
                    python_book = next(book for book in profession["supplement_books"] if book["id"] == "market_python")
                    self.assertIn(topic, python_book["topics"])
                    theory, practice = _track_cards(SimpleNamespace(root=ROOT), profession)
                    self.assertTrue(any(card.topic == topic for card in theory))
                    self.assertTrue(any(card.topic == topic for card in practice))
                    session = {"status": "completed", "goal_id": "goal", "profession_title": profession["title"],
                               "report": {"competencies": [
                        {"name": topic, "score": 30}]}}
                    plan = build_plan(services, session, profession, days=7, minutes_per_day=60)
                    task = next(task for task in plan["tasks"] if task["kind"] == "lesson")
                    self.assertEqual(task["book_id"], "market_python")
                    self.assertTrue(any(task["deck_id"] == ids["qa"] for task in plan["tasks"]
                                        if task["kind"] == "cards"))
                finally:
                    store.db.close()
                    track_store._db.close()

    def test_stale_tracks_catalog_entry_is_removed_and_devops_book_is_filled(self):
        with TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"AI_ANKI_SYLLABUS_DIR": str(Path(temp) / "syllabus")}):
                registry = DeckRegistry(Path(temp) / "registry.json", ROOT / "decks", Path(temp) / "decks")
                registry.load()
                tracks_path = ROOT / "decks" / "tracks.json"
                registry._add_file_entry(tracks_path, name="Tracks", scope="builtin")
                registry.save()
                registry.load()
                self.assertIsNone(registry.get(deck_id_for_path(tracks_path, scope="builtin")))

                services = SimpleNamespace(root=ROOT, data_dir=Path(temp), registry=registry,
                                           load_deck=registry.load_deck, _deck_cache={}, _contexts={})
                books = BookDecks(services)
                sy = get_syllabus("market_devops")
                qa_path, live_path = books.paths(sy)
                books._write(qa_path, {"cards": [], "retired_ids": []})
                books._write(live_path, {"cards": [], "retired_ids": []})
                books.state["built"][sy.id] = "previous-release"
                with patch("server.book_decks.all_syllabi", return_value=[sy]):
                    books.ensure_all()
                self.assertEqual(len(books._read(qa_path)["cards"]), 2)
                self.assertEqual(len(books._read(live_path)["cards"]), 1)
                source = registry.find_by_path(ROOT / "decks" / "market-devops.json")
                self.assertIn(source.deck_id, books.hidden())
                self.assertNotIn(books.deck_ids(sy)["qa"], books.hidden())
                data_sy = get_syllabus("market_data")
                books.build(data_sy)
                data_qa, data_live = books.paths(data_sy)
                self.assertEqual(len(books._read(data_qa)["cards"]), 14)
                self.assertEqual(len(books._read(data_live)["cards"]), 7)
