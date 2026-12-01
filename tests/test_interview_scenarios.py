"""Training scenario, persistence and user isolation without external models."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.interview_scenarios import salary_signal, relevant_vacancies
from server.interview_training import build_router
from server.interview_training_store import InterviewTrainingStore


ROOT = Path(__file__).resolve().parent.parent


class InterviewScenarioTest(unittest.TestCase):
    def test_salary_signal_requires_comparable_sample(self):
        goal = {"grade": "Junior", "currency": "RUR", "salary_gross": True, "desired_salary": 200000,
                "region": "Москва", "target_company": "", "vacancy_id": ""}
        vacancies = [{"external_id": str(i), "grade": "Junior", "region": "Москва", "currency": "RUR",
                      "salary_from": 90000, "salary_to": 110000, "gross": True} for i in range(5)]
        vacancies.append({"external_id": "other", "grade": "Junior", "region": "Казань",
                          "currency": "RUR", "salary_from": 500000, "salary_to": 600000, "gross": True})
        relevant = relevant_vacancies(goal, vacancies)
        self.assertEqual(len(relevant), 5)
        self.assertTrue(salary_signal(goal, relevant)["above_market"])
        self.assertFalse(salary_signal(goal, relevant[:4])["above_market"])

    def test_session_resumes_after_reopening_and_never_counts_as_certificate(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "interview_training.db"
            store = InterviewTrainingStore(path, ROOT / "decks" / "tracks.json")
            current = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False))

            def current_ctx():
                return current

            def evaluator(_ctx):
                return SimpleNamespace(evaluate=lambda *args, **kwargs:
                                       SimpleNamespace(score=80, feedback="Конкретный ответ."))

            services = SimpleNamespace(root=ROOT, data_dir=Path(temp), evaluator=evaluator)
            app = FastAPI()
            with patch("server.interview_training.InterviewTrainingStore", return_value=store):
                app.include_router(build_router(services, current_ctx))
            client = TestClient(app)
            try:
                goal = client.post("/api/interview-training/goals", json={
                    "profession_id": "track:python", "grade": "Junior"}).json()["goal"]
                started = client.post("/api/interview-training/sessions", json={"goal_id": goal["id"]})
                self.assertEqual(started.status_code, 201)
                session = started.json()["session"]
                self.assertEqual(session["status"], "active")
                self.assertNotIn("reference", session["current_question"])
                session_id = session["id"]
                current.user.id = 2
                self.assertEqual(client.get(f"/api/interview-training/sessions/{session_id}").status_code, 404)
                self.assertEqual(client.post(f"/api/interview-training/sessions/{session_id}/answers",
                                             json={"answer": "Чужой ответ"}).status_code, 404)
                current.user.id = 1
                answered = client.post(f"/api/interview-training/sessions/{session_id}/answers",
                                       json={"answer": "Мой проект с измеримым результатом"})
                self.assertEqual(answered.status_code, 200)
                self.assertEqual(answered.json()["session"]["index"], 1)
                store.db.close()
                reopened = InterviewTrainingStore(path, ROOT / "decks" / "tracks.json")
                try:
                    self.assertEqual(reopened.session(1, session_id)["index"], 1)
                    restarted = FastAPI()
                    with patch("server.interview_training.InterviewTrainingStore", return_value=reopened):
                        restarted.include_router(build_router(services, current_ctx))
                    resumed = TestClient(restarted)
                    self.assertEqual(resumed.get(f"/api/interview-training/sessions/{session_id}").json()["session"]["index"], 1)
                    for _ in range(session["total"] - 1):
                        response = resumed.post(f"/api/interview-training/sessions/{session_id}/answers",
                                                json={"answer": "Подробный ответ с примерами"})
                        self.assertEqual(response.status_code, 200)
                    finished = response.json()["session"]
                    self.assertEqual(finished["status"], "completed")
                    self.assertEqual(finished["report"]["score"], 80)
                    self.assertNotIn("certificate", finished)
                    self.assertEqual(resumed.post(f"/api/interview-training/sessions/{session_id}/answers",
                                                  json={"answer": "Ещё ответ"}).status_code, 409)
                    self.assertEqual(resumed.delete(f"/api/interview-training/goals/{goal['id']}").status_code, 200)
                    self.assertEqual(resumed.get(f"/api/interview-training/sessions/{session_id}").status_code, 404)
                finally:
                    reopened.db.close()
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
