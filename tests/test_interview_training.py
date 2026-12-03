"""Migration and ownership checks for employment interview training."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.interview_training import build_router
from server.interview_training_store import InterviewTrainingStore


class InterviewTrainingStoreTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "interview_training.db"
        self.tracks_path = Path(self.temp.name) / "tracks.json"
        self.tracks_path.write_text(json.dumps({"tracks": [
            {"id": "python", "title": "Python-разработчик", "decks": ["pro-python.json"]},
            {"id": "go", "title": "Go-разработчик", "decks": []},
        ]}), encoding="utf-8")
        self.store = InterviewTrainingStore(self.db_path, self.tracks_path)
        self.addCleanup(self.store.db.close)

    def test_seed_and_user_overrides_survive_reopening(self):
        builtins = self.store.list_professions(1)
        self.assertEqual(len(builtins), 2)
        python = self.store.get_profession(1, "track:python")
        self.assertEqual(python["book_id"], "pro_python")
        details = {key: python[key] for key in (
            "alternate_titles", "search_queries", "excluded_words", "specializations", "region",
            "grades", "sources")}
        details["search_queries"] = ["Python backend"]
        self.store.update_profession(1, "track:python", python["title"], details)
        self.assertEqual(self.store.get_profession(1, "track:python")["search_queries"], ["Python backend"])
        self.assertEqual(self.store.get_profession(2, "track:python")["search_queries"], ["Python-разработчик"])
        self.store.db.close()
        reopened = InterviewTrainingStore(self.db_path, self.tracks_path)
        self.addCleanup(reopened.db.close)
        self.assertEqual(reopened.get_profession(1, "track:python")["search_queries"], ["Python backend"])

    def test_custom_profession_is_private_and_removable(self):
        created = self.store.add_profession(1, "Аналитик", {"search_queries": ["аналитик данных"]})
        self.assertTrue(created["custom"])
        self.assertIsNone(self.store.get_profession(2, created["id"]))
        self.assertIsNone(self.store.update_profession(2, created["id"], "Чужая", {}))
        self.assertFalse(self.store.delete_profession(2, created["id"]))
        self.assertTrue(self.store.delete_profession(1, created["id"]))
        self.assertIsNone(self.store.get_profession(1, created["id"]))
        self.assertFalse(self.store.delete_profession(1, "track:python"))

    def test_api_enforces_ownership(self):
        current = SimpleNamespace(user=SimpleNamespace(id=1))

        def current_ctx():
            return current

        app = FastAPI()
        fake_services = SimpleNamespace(data_dir=Path(self.temp.name), root=Path(self.temp.name),
                                        config={"model": "test"}, bridge=None,
                                        check_client=lambda _ctx: SimpleNamespace(chat=lambda _messages:
                                            '{"summary":"Опыт Python подтверждён только текстом резюме",'
                                            '"skills":["Python"],"questions_to_verify":["Как тестировали SQL?"]}'))
        with patch("server.interview_training.InterviewTrainingStore", return_value=self.store):
            app.include_router(build_router(fake_services, current_ctx))
        client = TestClient(app)
        created = client.post("/api/interview-training/professions", json={"title": "Аналитик"})
        self.assertEqual(created.status_code, 201)
        profession_id = created.json()["profession"]["id"]
        goal = client.post("/api/interview-training/goals", json={
            "profession_id": profession_id, "grade": "Junior", "desired_salary": 120000})
        self.assertEqual(goal.status_code, 201)
        goal_id = goal.json()["goal"]["id"]
        uploaded = client.post(f"/api/interview-training/goals/{goal_id}/resume",
                               files={"file": ("resume.txt", "Python developer with SQL".encode(), "text/plain")})
        self.assertEqual(uploaded.status_code, 200)
        self.assertIn("Python developer", uploaded.json()["goal"]["resume_text"])
        analyzed = client.post(f"/api/interview-training/goals/{goal_id}/resume/analyze")
        self.assertEqual(analyzed.status_code, 200)
        self.assertEqual(analyzed.json()["goal"]["resume_analysis"]["skills"], ["Python"])
        own_question = client.post("/api/interview-training/questions", json={
            "profession_id": profession_id, "question": "Как проверить качество данных в отчёте?",
            "reference": "Проверить источник, полноту и согласованность данных."})
        self.assertEqual(own_question.status_code, 201)
        question_id = own_question.json()["question"]["id"]
        current.user.id = 2
        self.assertEqual(client.post(f"/api/interview-training/goals/{goal_id}/resume",
                                     files={"file": ("resume.txt", b"someone else's resume", "text/plain")}).status_code, 404)
        self.assertEqual(client.get(f"/api/interview-training/professions").status_code, 200)
        self.assertEqual(client.put(f"/api/interview-training/professions/{profession_id}",
                                    json={"title": "Чужая"}).status_code, 404)
        self.assertEqual(client.delete(f"/api/interview-training/professions/{profession_id}").status_code, 404)
        self.assertEqual(client.get("/api/interview-training/goals").json()["goals"], [])
        self.assertEqual(client.delete(f"/api/interview-training/goals/{goal_id}").status_code, 404)
        self.assertEqual(client.post("/api/interview-training/goals", json={
            "profession_id": profession_id}).status_code, 404)
        self.assertEqual(client.get("/api/interview-training/questions").json()["questions"], [])
        self.assertEqual(client.delete(f"/api/interview-training/questions/{question_id}").status_code, 404)
        self.assertEqual(client.post("/api/interview-training/companies", json={"name": "Example"}).status_code, 403)
        self.assertEqual(client.post("/api/interview-training/questions", json={
            "profession_id": "track:python", "question": "Как устроено тестирование кода?",
            "reference": "Нужно проверить основную и граничную ветви.", "shared": True}).status_code, 403)
        self.assertEqual(client.get("/api/interview-training/settings").status_code, 403)
        self.assertEqual(client.get("/api/interview-training/market/source-settings").status_code, 403)
        self.assertEqual(client.put("/api/interview-training/market/source-settings",
                                    json={"user_agent": "fake"}).status_code, 403)
        self.assertEqual(client.get("/api/interview-training/ai-settings").status_code, 403)
        self.assertEqual(client.get("/api/interview-training/scoring-settings").status_code, 403)
        current.user.is_admin = True
        companies = client.get("/api/interview-training/companies").json()["companies"]
        self.assertEqual(len(companies), 5)
        self.assertTrue(all(not company["stages"] for company in companies))
        self.assertEqual(client.delete(f"/api/interview-training/companies/{companies[0]['id']}").status_code, 409)
        self.assertEqual(client.post("/api/interview-training/companies", json={"name": "Example"}).status_code, 201)
        shared = client.post("/api/interview-training/questions", json={
            "profession_id": "track:python", "question": "Как устроено тестирование кода?",
            "reference": "Нужно проверить основную и граничную ветви.", "shared": True})
        self.assertEqual(shared.status_code, 201)
        self.assertEqual(len(client.get("/api/interview-training/questions?profession_id=track:python").json()["questions"]), 1)
        saved = client.put("/api/interview-training/settings", json={
            "enabled": False, "refresh_hours": 12, "max_vacancies": 15})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["settings"]["max_vacancies"], 15)
        source_settings = client.put("/api/interview-training/market/source-settings",
                                     json={"user_agent": "AI-Anki/2.0 (admin@example.com)"})
        self.assertEqual(source_settings.status_code, 200)
        self.assertEqual(client.get("/api/interview-training/market/source-settings").json()["user_agent"],
                         "AI-Anki/2.0 (admin@example.com)")
        self.assertEqual(client.put("/api/interview-training/ai-settings", json={
            "scenario_provider": "unknown"}).status_code, 422)
        ai_saved = client.put("/api/interview-training/ai-settings", json={
            "scenario_provider": "ollama", "evaluation_provider": "", "market_provider": "ollama"})
        self.assertEqual(ai_saved.status_code, 200)
        self.assertEqual(client.get("/api/interview-training/ai-settings").json()["settings"]["market_provider"], "ollama")
        self.assertEqual(client.put("/api/interview-training/scoring-settings", json={
            "hr_weight": 0, "technical_weight": 2, "practice_weight": 3}).status_code, 422)
        scoring = client.put("/api/interview-training/scoring-settings", json={
            "hr_weight": 1, "technical_weight": 2, "practice_weight": 3})
        self.assertEqual(scoring.status_code, 200)
        self.assertEqual(client.get("/api/interview-training/scoring-settings").json()["settings"]["practice_weight"], 3)
        market = client.get("/api/interview-training/market/track:python")
        self.assertEqual(market.status_code, 200)
        self.assertEqual(market.json()["summary"]["vacancy_count"], 0)

    def test_stage_one_database_is_migrated_without_losing_professions(self):
        self.store.db.close()
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.execute("DROP TABLE market_vacancies")
            db.execute("DROP TABLE market_refreshes")
            db.execute("DROP TABLE interview_market_settings")
            db.execute("DROP TABLE career_goals")
            db.execute("DROP TABLE training_sessions")
            db.execute("DROP TABLE training_code_runs")
            db.execute("DROP TABLE interview_companies")
            db.execute("DROP TABLE interview_questions")
            db.execute("DROP TABLE training_plans")
            db.execute("PRAGMA user_version = 1")
            db.execute("INSERT INTO professions VALUES (?, ?, ?, ?, ?, ?, ?)",
                       ("custom:old", 3, None, "Старая профессия", '{"search_queries":["old"]}', "t", "t"))
        migrated = InterviewTrainingStore(self.db_path, self.tracks_path)
        self.addCleanup(migrated.db.close)
        self.assertEqual(migrated.get_profession(3, "custom:old")["title"], "Старая профессия")
        self.assertEqual(migrated.market_settings()["refresh_hours"], 24)
        self.assertEqual(migrated.scoring_settings(), {"hr_weight": 1, "technical_weight": 1,
                                                        "practice_weight": 1})
        self.assertEqual(migrated.db.execute("PRAGMA user_version").fetchone()[0], 13)


if __name__ == "__main__":
    unittest.main()
