"""Standalone technology books, profession links, and progress migration."""
import json
import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import requests
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.progress import CardProgress, ProgressStore
from app.registry import DeckRegistry, deck_id_for_path
from decks.generate_technology_books import BOOKS, _legacy_build, build, syllabus_text
from server.book_decks import BookDecks
from server.interview_plans import build_plan
from server.interview_scenarios import _track_cards
from server.interview_training_store import InterviewTrainingStore
from server.kb_sources import SOURCES, TECHNOLOGY_DOCS, load_pages, sources_for_deck
from server.knowledge import KnowledgeStore, Page, chunk_page
from server.syllabus import get_syllabus, parse_syllabus, syllabus_for
from server.textbook import build_router
from server.tracks import TrackStore, build_router as tracks_router


ROOT = Path(__file__).resolve().parents[1]


class TechnologyBooksTest(unittest.TestCase):
    def test_every_technology_has_its_own_rag_source_and_cards(self):
        tracks = {item["id"]: item for item in json.loads((ROOT / "decks/tracks.json").read_text(encoding="utf-8"))["tracks"]}
        linked = {book for track in tracks.values() for book in track.get("supplement_books", [])}
        self.assertEqual(linked, {f"tech_{slug}" for slug in BOOKS})
        chapter_counts = set()
        for slug in BOOKS:
            with self.subTest(slug=slug):
                sy = get_syllabus(f"tech_{slug}")
                self.assertIsNotNone(sy)
                self.assertEqual(syllabus_for("", "", [f"tech-{slug}.json"]).id, sy.id)
                self.assertEqual((ROOT / "decks/syllabus" / f"tech_{slug}.txt").read_text(encoding="utf-8"), syllabus_text(slug))
                deck = json.loads((ROOT / "decks" / f"tech-{slug}.json").read_text(encoding="utf-8"))
                self.assertEqual(deck, build(slug))
                chapter_counts.add(len(sy.chapters))
                self.assertGreaterEqual(len(sy.chapters), 10)
                self.assertGreaterEqual(len(sy.lesson_titles()), 50)
                self.assertEqual(len(sy.lesson_titles()), len(set(sy.lesson_titles())))
                self.assertEqual([chapter.title.split(".", 1)[0] for chapter in sy.chapters],
                                 [str(number) for number in range(1, len(sy.chapters) + 1)])
                self.assertTrue(all(ch.description and len(ch.lessons) >= 5 for ch in sy.chapters))
                self.assertEqual(len(sy.lesson_details), len(sy.lesson_titles()))
                self.assertEqual(parse_syllabus(sy.id, sy.to_text()).lesson_details, sy.lesson_details)
                self.assertNotIn("articles", deck)
                self.assertTrue({card["topic"] for card in deck["cards"]} <= set(sy.lesson_titles()))
                source = "docker_docs" if slug == "docker" else "postgresql_docs" if slug == "databases" else "drf_docs" if slug == "drf" else f"{slug}_docs"
                self.assertIn(source, sources_for_deck("", deck["name"], deck["language"]))
                self.assertIn(source, SOURCES)
                for topic in {card["topic"] for card in deck["cards"]}:
                    cards = [card for card in deck["cards"] if card["topic"] == topic]
                    self.assertEqual([card["card_type"] for card in cards], ["text", "text", "live_code"])
        self.assertGreater(len(chapter_counts), 1)
        zabbix = get_syllabus("tech_zabbix")
        self.assertIn("Сбор данных и протоколы", zabbix.chapters[1].title)
        self.assertIn("Low-Level Discovery", zabbix.lesson_titles())
        self.assertIn("Автоматизация через Zabbix API", zabbix.lesson_titles())
        for sid in TECHNOLOGY_DOCS:
            self.assertGreaterEqual(len(SOURCES[sid].docs), 2)
            self.assertTrue(all(doc.url.startswith("https://") for doc in SOURCES[sid].docs))

    def test_book_is_visible_in_textbook_profession_and_interview_plan(self):
        with TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"AI_ANKI_SYLLABUS_DIR": str(Path(temp) / "syllabus")}):
                registry = DeckRegistry(Path(temp) / "registry.json", ROOT / "decks", Path(temp) / "decks")
                registry.load()
                knowledge = KnowledgeStore(Path(temp) / "knowledge.db")
                page = Page(name="redis-cache", title="Redis cache and invalidation",
                            url="https://redis.io/docs/latest/develop/use-cases/cache-aside/",
                            markdown="## Redis cache and invalidation\n\n" +
                                     "Redis cache-aside stores a value with a TTL. Invalidate the Redis key after updating the primary database. " * 8)
                prompts = []
                llm = SimpleNamespace(stream=lambda messages: prompts.append(messages) or
                                      iter(["Redis использует ключи для кеширования. " * 10 + "[1]"]))
                services = SimpleNamespace(root=ROOT, data_dir=Path(temp), registry=registry,
                                           load_deck=registry.load_deck, _deck_cache={}, _contexts={},
                                           knowledge=knowledge, config={}, pass_score=lambda _ctx: 75,
                                           textbook_llm=lambda: llm, textbook_model=lambda: "test-model")
                services.books = BookDecks(services)
                sy = get_syllabus("tech_redis")
                services.books.build(sy)
                ids = services.books.deck_ids(sy)
                self.assertEqual(set(ids), {"qa", "live"})
                counts = services.books.lesson_counts(sy)
                self.assertEqual(sum(count["qa"] for count in counts.values()), 4)
                self.assertEqual(sum(count["live"] for count in counts.values()), 2)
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
                    self.assertFalse(any(topic["has_article"] for topic in book.json()["topics"]))
                    topic = build("redis")["cards"][0]["topic"]
                    self.assertEqual(book.json()["book"]["chapter_descriptions"][sy.chapters[0].title],
                                     sy.chapters[0].description)
                    self.assertEqual(next(t for t in book.json()["topics"] if t["name"] == topic)["description"],
                                     sy.lesson_details[topic])
                    self.assertIsNone(client.get(f"/api/textbook/{ids['qa']}/article", params={"topic": topic}).json()["article"])
                    self.assertEqual(client.post(f"/api/textbook/{ids['qa']}/article/stream", json={"topic": topic}).status_code, 409)
                    self.assertEqual(client.post(f"/api/textbook/{ids['qa']}/ask", json={"topic": topic, "question": "Redis?"}).status_code, 409)
                    with self.assertRaises(HTTPException):
                        services.lesson_context(sy, topic)
                    knowledge.replace_source("redis_docs", 1, chunk_page(page))
                    knowledge.replace_source("wikipedia_ru", 1, chunk_page(page))
                    self.assertIn(sy.lesson_details[topic], services.lesson_context(sy, topic))
                    book = client.get(f"/api/textbook/{ids['qa']}")
                    self.assertEqual({source["id"] for source in book.json()["sources"]}, {"redis_docs"})
                    article = client.post(f"/api/textbook/{ids['qa']}/article/stream", json={"topic": topic})
                    self.assertEqual(article.status_code, 200)
                    events = [json.loads(line) for line in article.text.splitlines()]
                    self.assertEqual(events[0]["model"], "test-model")
                    self.assertTrue(any("redis.io" in source["url"] for source in events[0]["sources"]))
                    self.assertIn("Redis", events[1]["text"])
                    self.assertIn(sy.lesson_details[topic], str(prompts[0]))
                    self.assertIsNotNone(knowledge.get_article(sy.key, topic))
                    expanded_topic = "Cache-aside"
                    self.assertIn(expanded_topic, sy.lesson_titles())
                    self.assertIn(sy.lesson_details[expanded_topic], services.lesson_context(sy, expanded_topic))
                    expanded_article = client.post(f"/api/textbook/{ids['qa']}/article/stream",
                                                   json={"topic": expanded_topic})
                    self.assertEqual(expanded_article.status_code, 200)
                    self.assertIsNotNone(knowledge.get_article(sy.key, expanded_topic))
                    self.assertTrue(next(t for t in client.get(f"/api/textbook/{ids['qa']}").json()["topics"]
                                         if t["name"] == topic)["has_article"])
                    answer = client.post(f"/api/textbook/{ids['qa']}/ask", json={"topic": topic, "question": "Как инвалидировать Redis?"})
                    self.assertEqual(answer.status_code, 200)
                    self.assertTrue(any("redis.io" in source["url"] for source in json.loads(answer.text.splitlines()[0])["sources"]))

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
                    knowledge._db.close()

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

    def test_technology_group_indexes_only_related_sources_and_articles(self):
        with TemporaryDirectory() as temp:
            with patch.dict(os.environ, {"AI_ANKI_SYLLABUS_DIR": str(Path(temp) / "syllabus")}):
                registry = DeckRegistry(Path(temp) / "registry.json", ROOT / "decks", Path(temp) / "decks")
                registry.load()
                selected = []
                indexer = SimpleNamespace(start=lambda ids, *_args, **_kwargs: selected.extend(ids) or True)
                knowledge = KnowledgeStore(Path(temp) / "knowledge.db")
                services = SimpleNamespace(root=ROOT, data_dir=Path(temp), registry=registry,
                                           load_deck=registry.load_deck, _deck_cache={}, _contexts={},
                                           knowledge=knowledge, indexer=indexer, config={},
                                           rag_client=lambda: None, embed_model=lambda: "test-embed")
                services.books = BookDecks(services)
                ctx = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=True), dir=Path(temp), lock=RLock())
                app = FastAPI()
                app.include_router(build_router(services, lambda: ctx))
                client = TestClient(app)
                try:
                    response = client.post("/api/knowledge/rebuild", json={"source_id": "technology"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(set(selected), {*TECHNOLOGY_DOCS, "docker_docs"})
                    self.assertEqual(client.post("/api/textbook/generate-all", json={"group": "technology"}).status_code, 409)
                    page = Page(name="documentation", title="Technology documentation", url="https://example.test/docs",
                                markdown="## Technology documentation\n\n" + "official source for technology lessons " * 12)
                    for sid in (*TECHNOLOGY_DOCS, "docker_docs"):
                        knowledge.replace_source(sid, 1, chunk_page(page))
                    fake_threading = SimpleNamespace(Thread=lambda *_args, **_kwargs: SimpleNamespace(start=lambda: None))
                    with patch("server.textbook.threading", fake_threading):
                        response = client.post("/api/textbook/generate-all", json={"group": "technology"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["queued"], sum(len(get_syllabus(f"tech_{slug}").lesson_titles()) for slug in BOOKS))
                finally:
                    knowledge._db.close()

    def test_one_unavailable_document_does_not_drop_the_whole_rag_source(self):
        source = replace(SOURCES["elasticsearch_docs"], docs=SOURCES["elasticsearch_docs"].docs[:2])
        html = ('<article id="markdown-content"><h1>Elasticsearch analyzer</h1><p>' +
                "The analyzer splits text into terms for full-text search. " * 12 + "</p></article>").encode()
        response = SimpleNamespace(content=html, headers={"content-type": "text/html"})
        log = []
        with patch("server.kb_sources._get", side_effect=[requests.ConnectionError("temporary"), response]):
            pages = load_pages(source, log.append, lambda *_args: None)
        self.assertEqual(len(pages), 1)
        self.assertTrue(any("пропущена" in message for message in log))
        self.assertTrue(chunk_page(pages[0]))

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
