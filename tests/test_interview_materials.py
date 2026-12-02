"""Private generated study material remains owner-scoped and uses existing SRS progress."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.progress import ProgressStore
from server.interview_materials import generate_pack, material_deck
from server.interview_training import build_router
from server.interview_training_store import InterviewTrainingStore


ROOT = Path(__file__).resolve().parent.parent


class InterviewMaterialsTest(unittest.TestCase):
    def test_generation_deduplicates_interview_questions(self):
        plan = {"id": "plan-1", "profession_title": "Аналитик"}
        task = {"topic": "SQL", "lesson": None, "materials": []}
        question = "Как проверить полноту таблицы пользователей?"
        payload = {"lesson": "Разберите полноту данных по ключевым полям. " * 4,
                   "cards": [{"kind": "theory", "question": question,
                              "reference": "Проверьте пустые ключи и ожидаемое количество строк."},
                             {"kind": "scenario", "question": "Как проверить изменение данных после загрузки?",
                              "reference": "Сравните суммы, количество строк и доли пропусков."}]}
        client = SimpleNamespace(chat=lambda _messages: json.dumps(payload, ensure_ascii=False))
        pack = generate_pack(client, plan=plan, task=task, report={"questions": []},
                             existing=[question], context="", language="", code_track=False)
        self.assertEqual(len(pack["cards"]), 1)
        self.assertEqual(pack["cards"][0]["kind"], "scenario")
        plan["generated"] = {"SQL": pack}
        self.assertEqual(material_deck(plan).cards[0].topic, "SQL")

    def test_code_tasks_enter_personal_code_deck(self):
        plan = {"id": "plan-code", "profession_title": "Python-разработчик"}
        task = {"topic": "Функции", "lesson": "Функции", "materials": []}
        payload = {"lesson": "Разберите аргументы функций и краевые случаи. " * 4,
                   "cards": [{"kind": "live_coding", "question": "Напишите функцию подсчёта частот элементов списка.",
                              "reference": "Используйте словарь для подсчёта и проверьте пустой список.",
                              "language": "python"}]}
        client = SimpleNamespace(chat=lambda _messages: json.dumps(payload, ensure_ascii=False))
        pack = generate_pack(client, plan=plan, task=task, report={"questions": []},
                             existing=[], context="", language="python", code_track=True)
        plan["generated"] = {"Функции": pack}
        self.assertTrue(material_deck(plan).cards[0].needs_code_editor)

    def test_plan_materials_are_private_reviewable_and_deletable(self):
        with TemporaryDirectory() as temp:
            store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks" / "tracks.json")
            try:
                goal = store.add_goal(1, "track:python", {"grade": "Junior"})
                report_question = "Как работает индекс в таблице данных?"
                session = store.add_session(1, goal["id"], {
                    "status": "completed", "profession_id": "track:python",
                    "report": {"questions": [{"topic": "SQL", "question": report_question,
                                             "reference": "Индекс ускоряет поиск.", "feedback": "Нужен пример.",
                                             "score": 30}]}})
                plan = store.add_plan(1, session["id"], {"goal_id": goal["id"],
                    "profession_title": "Python-разработчик", "tasks": [{"id": "task-sql", "kind": "review",
                    "topic": "SQL", "lesson": None, "book_id": None, "materials": [], "done": False}]})
                output = {"lesson": "Индексы ускоряют поиск, но требуют обслуживания. " * 4,
                          "cards": [{"kind": "theory", "question": report_question,
                                     "reference": "Индекс ускоряет поиск строк по ключу."},
                                    {"kind": "scenario", "question": "Как диагностировать медленный запрос с фильтром?",
                                     "reference": "Проверьте план выполнения и селективность индекса."}]}
                current = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False), lock=RLock(),
                                          progress=ProgressStore(Path(temp) / "progress.json"))
                services = SimpleNamespace(root=ROOT, data_dir=Path(temp), config={}, bridge=None,
                    check_client=lambda _ctx: SimpleNamespace(chat=lambda _messages: json.dumps(output, ensure_ascii=False)),
                    evaluator=lambda _ctx: SimpleNamespace(evaluate=lambda *args, **kwargs:
                        SimpleNamespace(score=82, feedback="Ответ принят")),
                    pass_score=lambda _ctx: 75)
                app = FastAPI()
                with patch("server.interview_training.InterviewTrainingStore", return_value=store):
                    app.include_router(build_router(services, lambda: current))
                client = TestClient(app)
                endpoint = f"/api/interview-training/plans/{plan['id']}"
                current.user.id = 2
                self.assertEqual(client.post(f"{endpoint}/materials/task-sql/generate").status_code, 404)
                current.user.id = 1
                generated = client.post(f"{endpoint}/materials/task-sql/generate")
                self.assertEqual(generated.status_code, 200)
                cards = generated.json()["plan"]["generated"]["SQL"]["cards"]
                self.assertEqual(len(cards), 1)
                self.assertEqual(set(generated.json()["plan"]["generated"]["SQL"]["missing_kinds"]),
                                 {"theory", "mini_project"})
                self.assertEqual(client.post(f"{endpoint}/materials/task-sql/generate").status_code, 422)
                study = client.get(f"{endpoint}/study?topic=SQL").json()
                self.assertEqual((study["total"], study["due"], study["new"]), (1, 1, 1))
                card_id = study["card"]["id"]
                answer = client.post(f"{endpoint}/study/{card_id}", json={"answer": "Проверю план выполнения"})
                self.assertEqual(answer.status_code, 200)
                self.assertEqual(answer.json()["score"], 82)
                self.assertEqual(client.get(f"{endpoint}/study?topic=SQL").json()["due"], 0)
                self.assertEqual(client.post(f"{endpoint}/study/{card_id}", json={"answer": "Повтор"}).status_code, 409)
                output["cards"][1]["kind"] = "theory"
                output["cards"][1]["question"] = "Как найти пропущенные строки после загрузки данных?"
                added = client.post(f"{endpoint}/materials/task-sql/generate")
                self.assertEqual(added.status_code, 200)
                self.assertEqual(len(added.json()["plan"]["generated"]["SQL"]["cards"]), 2)
                self.assertEqual(current.progress.data[f"interview-plan:{plan['id']}"][card_id].attempts, 1)
                removed = client.delete(f"{endpoint}/materials/{card_id}")
                self.assertEqual(removed.status_code, 200)
                self.assertNotIn("Как диагностировать медленный запрос с фильтром?", str(removed.json()["plan"]))
                self.assertNotIn(card_id, current.progress.data.get(f"interview-plan:{plan['id']}", {}))
                output["cards"][1]["kind"] = "scenario"
                output["cards"][1]["question"] = "Как диагностировать медленный запрос с фильтром?"
                self.assertEqual(client.post(f"{endpoint}/materials/task-sql/generate").status_code, 422)
                self.assertEqual(client.delete(f"{endpoint}/materials?topic=SQL").status_code, 200)
                self.assertEqual(client.get(f"{endpoint}/study?topic=SQL").status_code, 404)
                self.assertEqual(client.delete(endpoint).status_code, 200)
                self.assertNotIn(f"interview-plan:{plan['id']}", current.progress.data)
                replacement = store.add_plan(1, session["id"], {"goal_id": goal["id"],
                    "profession_title": "Python-разработчик", "tasks": [{"id": "task-sql", "kind": "review",
                    "topic": "SQL", "lesson": None, "book_id": None, "materials": [], "done": False}]})
                second = f"/api/interview-training/plans/{replacement['id']}"
                self.assertEqual(client.post(f"{second}/materials/task-sql/generate").status_code, 200)
                second_card = client.get(f"{second}/study?topic=SQL").json()["card"]["id"]
                self.assertEqual(client.post(f"{second}/study/{second_card}",
                                             json={"answer": "Проверю строки"}).status_code, 200)
                self.assertEqual(client.delete(f"/api/interview-training/goals/{goal['id']}").status_code, 200)
                self.assertNotIn(f"interview-plan:{replacement['id']}", current.progress.data)
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
