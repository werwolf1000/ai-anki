"""Private question import, deduplication and editing."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.interview_training import build_router
from server.interview_training_store import InterviewTrainingStore


ROOT = Path(__file__).resolve().parent.parent


class QuestionImportTest(unittest.TestCase):
    def test_json_import_is_deduplicated_private_and_editable(self):
        with TemporaryDirectory() as temp:
            store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks" / "tracks.json")
            current = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False))
            services = SimpleNamespace(root=ROOT, data_dir=Path(temp))
            app = FastAPI()
            with patch("server.interview_training.InterviewTrainingStore", return_value=store):
                app.include_router(build_router(services, lambda: current))
            client = TestClient(app)
            payload = [{"question": "Каким образом работает сборщик мусора в Python?",
                        "reference": "Счётчик ссылок и циклический сборщик освобождают недостижимые объекты.",
                        "grade": "Junior", "section": "technical"},
                       {"question": "Как работает сборщик?"}]
            try:
                def upload():
                    return client.post("/api/interview-training/questions/import",
                                       data={"profession_id": "track:python"},
                                       files={"file": ("questions.json", io.BytesIO(json.dumps(payload).encode()),
                                                       "application/json")})

                first = upload()
                self.assertEqual(first.status_code, 201)
                self.assertEqual(first.json()["created"], 1)
                self.assertEqual(first.json()["invalid"], 1)
                self.assertEqual(upload().json()["duplicates"], 1)
                question = client.get("/api/interview-training/questions?profession_id=track:python").json()["questions"][0]
                self.assertFalse(question["shared"])
                current.user.id = 2
                self.assertEqual(client.get("/api/interview-training/questions?profession_id=track:python").json()["questions"], [])
                self.assertEqual(client.put(f"/api/interview-training/questions/{question['id']}", json={
                    "profession_id": "track:python", "question": question["question"],
                    "reference": "Обновлённый ожидаемый ответ с подробностями"}).status_code, 404)
                current.user.id = 1
                updated = client.put(f"/api/interview-training/questions/{question['id']}", json={
                    "profession_id": "track:python", "question": question["question"],
                    "reference": "Обновлённый ожидаемый ответ с подробностями"})
                self.assertEqual(updated.status_code, 200)
                self.assertIn("Обновлённый", updated.json()["question"]["reference"])
            finally:
                store.db.close()

    def test_text_import_uses_model_without_attributing_company(self):
        with TemporaryDirectory() as temp:
            store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks" / "tracks.json")
            model = SimpleNamespace(chat=lambda _messages: json.dumps({"questions": [{
                "question": "Что происходит при исключении в корутине Python?",
                "reference": "Исключение передаётся ожидающему вызову и может быть обработано.",
                "company_name": "Выдуманная компания", "section": "technical"}]}, ensure_ascii=False))
            services = SimpleNamespace(root=ROOT, data_dir=Path(temp), check_client=lambda _ctx: model)
            app = FastAPI()
            with patch("server.interview_training.InterviewTrainingStore", return_value=store):
                app.include_router(build_router(services, lambda: SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False))))
            try:
                response = TestClient(app).post("/api/interview-training/questions/import",
                    data={"profession_id": "track:python"},
                    files={"file": ("notes.md", "Разбор работы Python корутин и обработки исключений в команде".encode(),
                                    "text/markdown")})
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["created"], 1)
                self.assertEqual(store.questions(1, "track:python")[0]["company_name"], "")
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
