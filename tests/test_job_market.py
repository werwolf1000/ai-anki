"""Market summaries and user-scoped vacancy storage tests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.interview_training_store import InterviewTrainingStore
from server.interview_training import build_router
from server.job_market import market_summary


class JobMarketTest(unittest.TestCase):
    def test_salary_groups_do_not_mix_currency_region_or_tax(self):
        def vacancy(region, currency, gross, low, high):
            return {"region": region, "currency": currency, "gross": gross,
                    "salary_from": low, "salary_to": high, "skills": ["Python"], "employer": "Example"}
        summary = market_summary([
            vacancy("Москва", "RUR", True, 100, 200),
            vacancy("Москва", "RUR", True, 200, 300),
            vacancy("Москва", "RUR", False, 300, 400),
            vacancy("Санкт-Петербург", "RUR", True, 400, 500),
            vacancy("Москва", "USD", True, 1, 2),
            vacancy("Москва", "RUR", True, None, 500),
        ])
        self.assertEqual(summary["vacancy_count"], 6)
        self.assertEqual(summary["salary_count"], 5)
        self.assertEqual(len(summary["salary_groups"]), 4)
        main = next(group for group in summary["salary_groups"] if group["sample_size"] == 2)
        self.assertEqual(main["median"], 200)
        self.assertEqual((main["minimum"], main["maximum"]), (100, 300))
        self.assertEqual(summary["skills"][0]["count"], 6)

    def test_grade_and_experience_summaries_keep_sample_sizes(self):
        summary = market_summary([
            {"grade": "Junior", "experience": "Нет опыта", "region": "Москва", "currency": "RUR",
             "gross": True, "salary_from": 100000, "salary_to": 120000, "skills": ["Python"]},
            {"grade": "Middle", "experience": "От 3 до 6 лет", "region": "Москва", "currency": "RUR",
             "gross": True, "salary_from": 200000, "salary_to": 240000, "skills": ["Python", "SQL"]},
            {"grade": "Junior", "experience": "Нет опыта", "region": "Казань", "currency": "RUR",
             "gross": True, "salary_from": None, "salary_to": None, "skills": ["SQL"]},
        ])
        self.assertEqual(summary["experience"]["Нет опыта"], 2)
        self.assertEqual(summary["regions"]["Москва"], 2)
        self.assertEqual(summary["skills"][0]["percent"], 66.7)
        self.assertEqual(len(summary["grade_salary_groups"]), 2)
        self.assertEqual(summary["grade_salary_groups"][0]["sample_size"], 1)
        self.assertEqual(sum(item["sample_size"] for item in summary["grade_skills"]), 3)

    def test_upsert_keeps_first_seen_and_user_scope(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            tracks = path / "tracks.json"
            tracks.write_text('{"tracks": [{"id":"python","title":"Python-разработчик","decks":[]}]}', encoding="utf-8")
            store = InterviewTrainingStore(path / "training.db", tracks)
            try:
                first = {"source": "hh", "external_id": "123", "title": "Python Developer", "skills": []}
                refresh = store.begin_refresh(1, "track:python", "hh")
                store.complete_refresh(refresh, 1, "track:python", [first], 1)
                before = store.db.execute("SELECT first_seen_at FROM market_vacancies").fetchone()[0]
                next_refresh = store.begin_refresh(1, "track:python", "hh")
                store.complete_refresh(next_refresh, 1, "track:python", [dict(first, title="Senior Python Developer")], 1)
                self.assertEqual(len(store.vacancies(1, "track:python")), 1)
                self.assertEqual(store.vacancies(1, "track:python")[0]["title"], "Senior Python Developer")
                self.assertEqual(store.vacancies(2, "track:python"), [])
                self.assertEqual(store.db.execute("SELECT first_seen_at FROM market_vacancies").fetchone()[0], before)
            finally:
                store.db.close()

    def test_successful_refresh_removes_irrelevant_vacancies_only_for_owner(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            tracks = path / "tracks.json"
            tracks.write_text('{"tracks": [{"id":"php","title":"PHP-разработчик","decks":[]}]}', encoding="utf-8")
            store = InterviewTrainingStore(path / "training.db", tracks)
            try:
                stale = {"source": "hh", "external_id": "1", "title": "SEO-специалист", "skills": []}
                relevant = {"source": "hh", "external_id": "2", "title": "PHP-разработчик", "skills": []}
                older_relevant = {"source": "hh", "external_id": "3", "title": "Backend Developer PHP", "skills": []}
                first = store.begin_refresh(1, "track:php", "hh")
                store.complete_refresh(first, 1, "track:php", [relevant, older_relevant], 2)
                with store.lock, store.db:
                    for user_id in (1, 2):
                        store.db.execute("INSERT INTO market_vacancies VALUES (?,?,?,?,?,?,?)",
                                         (user_id, "track:php", "hh", "1", json.dumps(stale), "old", "old"))
                refreshed = store.begin_refresh(1, "track:php", "hh")
                store.complete_refresh(refreshed, 1, "track:php", [relevant], 1)
                self.assertEqual({item["external_id"] for item in store.vacancies(1, "track:php")}, {"2", "3"})
                self.assertEqual([item["external_id"] for item in store.vacancies(2, "track:php")], ["1"])
            finally:
                store.db.close()

    def test_ai_analysis_is_private_and_invalidated_when_description_changes(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            tracks = path / "tracks.json"
            tracks.write_text('{"tracks": [{"id":"python","title":"Python-разработчик","decks":[]}]}', encoding="utf-8")
            store = InterviewTrainingStore(path / "training.db", tracks)
            vacancy = {"source": "hh", "external_id": "123", "title": "Python Developer",
                       "description": "Требуется Python и знание SQL для разработки сервиса", "skills": []}
            try:
                refresh = store.begin_refresh(1, "track:python", "hh")
                store.complete_refresh(refresh, 1, "track:python", [vacancy], 1)
                analysis = {"skills": ["Python"], "requirements": ["Знание SQL"], "generated_by_ai": True}
                self.assertFalse(store.save_vacancy_analysis(2, "track:python", "123", vacancy, analysis))
                self.assertTrue(store.save_vacancy_analysis(1, "track:python", "123", vacancy, analysis))
                self.assertEqual(market_summary(store.vacancies(1, "track:python"))["analyzed_count"], 1)
                same = store.begin_refresh(1, "track:python", "hh")
                store.complete_refresh(same, 1, "track:python", [dict(vacancy)], 1)
                self.assertIn("ai_analysis", store.vacancy(1, "track:python", "123"))
                changed = store.begin_refresh(1, "track:python", "hh")
                store.complete_refresh(changed, 1, "track:python", [dict(vacancy, description="Новые требования")], 1)
                self.assertNotIn("ai_analysis", store.vacancy(1, "track:python", "123"))
            finally:
                store.db.close()

    def test_description_analysis_endpoint_requires_ownership(self):
        root = Path(__file__).resolve().parent.parent
        with TemporaryDirectory() as temp:
            path = Path(temp)
            store = InterviewTrainingStore(path / "training.db", root / "decks" / "tracks.json")
            refresh = store.begin_refresh(1, "track:python", "hh")
            store.complete_refresh(refresh, 1, "track:python", [{"source": "hh", "external_id": "42",
                "title": "Python Developer", "description": "Требуется уверенное знание Python и опыт работы с SQL.",
                "requirements": "Python, SQL", "responsibilities": "Разработка сервиса"}], 1)
            current = SimpleNamespace(user=SimpleNamespace(id=2, is_admin=False))
            model = SimpleNamespace(chat=lambda _messages: '{"skills":["Python"],"requirements":["Знание SQL"]}')
            services = SimpleNamespace(root=root, data_dir=path, check_client=lambda _ctx: model)
            app = FastAPI()
            with patch("server.interview_training.InterviewTrainingStore", return_value=store):
                app.include_router(build_router(services, lambda: current))
            try:
                client = TestClient(app)
                url = "/api/interview-training/market/track:python/vacancies/42/analyze"
                self.assertEqual(client.post(url).status_code, 404)
                current.user.id = 1
                self.assertEqual(client.post(url).status_code, 200)
                self.assertEqual(store.vacancy(1, "track:python", "42")["ai_analysis"]["skills"], ["Python"])
            finally:
                store.db.close()

    def test_cancelled_refresh_cannot_write_partial_vacancies(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            tracks = path / "tracks.json"
            tracks.write_text('{"tracks": [{"id":"python","title":"Python-разработчик","decks":[]}]}', encoding="utf-8")
            store = InterviewTrainingStore(path / "training.db", tracks)
            try:
                refresh = store.begin_refresh(1, "track:python", "hh", 40)
                store.progress_refresh(refresh, 3, 40)
                self.assertFalse(store.cancel_refresh(2, "track:python", refresh))
                self.assertTrue(store.cancel_refresh(1, "track:python", refresh))
                store.complete_refresh(refresh, 1, "track:python",
                                       [{"source": "hh", "external_id": "1", "title": "Partial"}], 1)
                self.assertEqual(store.vacancies(1, "track:python"), [])
                self.assertEqual(store.last_refresh(1, "track:python")["status"], "cancelled")
                self.assertEqual(store.last_refresh(1, "track:python")["processed_count"], 3)
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
