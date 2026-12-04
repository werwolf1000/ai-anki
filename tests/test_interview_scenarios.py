"""Training scenario, persistence and user isolation without external models."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.deck import Card
from server.interview_scenarios import (build_report, build_scenario, goal_profession_conflict,
                                        public_session, salary_signal, relevant_vacancies)
from server.interview_plans import attach_srs_progress, build_plan
from server.syllabus import get_syllabus
from server.interview_training import build_router
from server.interview_training_store import InterviewTrainingStore


ROOT = Path(__file__).resolve().parent.parent


class InterviewScenarioTest(unittest.TestCase):
    def test_goal_profession_conflict_only_flags_explicit_stack_mismatch(self):
        self.assertTrue(goal_profession_conflict("разработчик python", "PHP-разработчик"))
        self.assertFalse(goal_profession_conflict("Python-разработчик", "Python-разработчик"))
        self.assertFalse(goal_profession_conflict("Backend-разработчик", "PHP-разработчик"))
        self.assertFalse(goal_profession_conflict("разработчик Python и PHP", "PHP-разработчик"))

    def test_legacy_python_goal_linked_to_php_must_be_corrected(self):
        with TemporaryDirectory() as temp:
            store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks" / "tracks.json")
            ctx = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False))
            services = SimpleNamespace(root=ROOT, data_dir=Path(temp))
            app = FastAPI()
            with patch("server.interview_training.InterviewTrainingStore", return_value=store):
                app.include_router(build_router(services, lambda: ctx))
            client = TestClient(app)
            try:
                wrong_goal = {"profession_id": "track:php", "position": "разработчик python", "grade": "Middle"}
                self.assertEqual(client.post("/api/interview-training/goals", json=wrong_goal).status_code, 422)
                legacy = store.add_goal(1, "track:php", {"position": "разработчик python", "grade": "Middle"})
                goal_id = legacy["id"]
                listed = client.get("/api/interview-training/goals").json()["goals"][0]
                self.assertEqual(listed["profession_title"], "PHP-разработчик")
                self.assertTrue(listed["profession_mismatch"])
                self.assertEqual(client.post("/api/interview-training/sessions", json={"goal_id": goal_id}).status_code, 409)
                self.assertEqual(client.put(f"/api/interview-training/goals/{goal_id}", json=wrong_goal).status_code, 422)

                store.add_session(1, goal_id, {"status": "completed", "profession_id": "track:php",
                                               "questions": [{"card": {"question": "PHP question"}}],
                                               "report": {"gaps": ["PHP"]}})
                corrected = client.put(f"/api/interview-training/goals/{goal_id}", json={
                    "profession_id": "track:python", "position": "разработчик python", "grade": "Middle"})
                self.assertEqual(corrected.status_code, 200)
                self.assertFalse(client.get("/api/interview-training/goals").json()["goals"][0]["profession_mismatch"])
                self.assertEqual(client.post("/api/interview-training/sessions", json={
                    "goal_id": goal_id, "format": "weak_topics"}).status_code, 422)
                started = client.post("/api/interview-training/sessions", json={"goal_id": goal_id})
                self.assertEqual(started.status_code, 201)
                self.assertEqual(store.session(1, started.json()["session"]["id"])["profession_id"], "track:python")
            finally:
                store.db.close()

    def test_report_matrix_only_claims_tested_competencies(self):
        questions = []
        for topic, score in (("SQL", 30), ("Python", 70), ("API", 90)):
            questions.append({"kind": "technical", "topic": topic, "score": score,
                              "card": {"question": f"Вопрос {topic}", "reference": f"Ответ {topic}"},
                              "answer": "Мой ответ", "feedback": "Комментарий"})
        report = build_report({"questions": questions, "salary_signal": {"sample_size": 0},
                               "market_sample_size": 0})
        self.assertEqual(report["score"], 63.3)
        self.assertEqual(report["critical_gaps"], ["SQL"])
        self.assertEqual(report["competency_matrix"][0]["gap"], 30)
        self.assertEqual(report["confidence"], "низкая")
        self.assertNotIn("фактического грейда", report["grade_alignment"])

    def test_report_uses_session_scoring_weights(self):
        questions = [{"kind": kind, "topic": kind, "score": score,
                      "card": {"question": kind, "reference": "Эталон"},
                      "answer": "Ответ", "feedback": "Оценка"}
                     for kind, score in (("hr", 20), ("technical", 80), ("practice", 100))]
        report = build_report({"questions": questions, "score_weights": {
            "hr_weight": 1, "technical_weight": 2, "practice_weight": 3},
            "salary_signal": {"sample_size": 0}, "market_sample_size": 0})
        self.assertEqual(report["score"], 80)
        self.assertEqual(report["section_scores"], {"hr": 20, "technical": 80, "practice": 100})
        self.assertEqual(report["score_weights"]["practice_weight"], 3)

    def test_plan_links_existing_lesson_and_decks(self):
        lesson = get_syllabus("pro_python").lesson_titles()[0]
        progress = {"due": 4}
        calls = []

        def deck_topics(_ctx, deck_id):
            calls.append(deck_id)
            return {"topics": [{"name": lesson, "total": 12, "due": progress["due"],
                                "new": 2, "weak": 1}]}

        services = SimpleNamespace(
            books=SimpleNamespace(deck_ids=lambda _sy: {"qa": "qa-id", "live": "live-id"}),
            deck_topics=deck_topics,
            knowledge=SimpleNamespace(fts_search=lambda _query, _sources, limit: [7],
                                      get_chunks=lambda _ids: [{"title": "Python docs", "url": "https://docs.python.org/3/"}]),
            videos=SimpleNamespace(links=lambda _book, _lesson: {"pin": [{"video": "v1", "start": 12}]},
                                   get=lambda _id: {"title": "Python lesson"}),
        )
        session = {"status": "completed", "profession_title": "Python-разработчик", "goal_id": "goal-1",
                   "report": {"competencies": [{"name": lesson, "score": 40, "sample_size": 1}]}}
        plan = build_plan(services, session, {"book_id": "pro_python", "track_id": "python",
                                              "title": "Python-разработчик"}, days=14, minutes_per_day=60)
        self.assertTrue(any(t["kind"] == "lesson" and t["lesson"] == lesson and t["book_id"] == "pro_python"
                            for t in plan["tasks"]))
        self.assertTrue(any(t["kind"] == "cards" and t["deck_id"] == "qa-id" for t in plan["tasks"]))
        self.assertTrue(any(t["kind"] == "practice" and t["deck_id"] == "live-id" for t in plan["tasks"]))
        self.assertTrue(any(t["kind"] == "mini_interview" and t["lesson"] == lesson
                            and t["deck_id"] == "qa-id" for t in plan["tasks"]))
        lesson_task = next(t for t in plan["tasks"] if t["kind"] == "lesson")
        self.assertEqual(lesson_task["materials"][0]["title"], "Python docs")
        self.assertEqual(lesson_task["videos"][0]["id"], "v1")
        self.assertNotIn("srs_state", plan["tasks"][0])
        attach_srs_progress(services, object(), plan)
        cards = next(t for t in plan["tasks"] if t["kind"] == "cards")
        self.assertEqual(cards["srs_state"], {"total": 12, "due": 4, "new": 2, "weak": 1})
        self.assertEqual(calls.count("qa-id"), 1)
        mini = next(t for t in plan["tasks"] if t["kind"] == "mini_interview")
        self.assertEqual(mini["srs_state"]["total"], 12)
        progress["due"] = 3
        attach_srs_progress(services, object(), plan)
        self.assertEqual(cards["srs_state"]["due"], 3)

    def test_curated_question_bank_can_drive_custom_profession(self):
        bank = [{"grade": "Junior", "company_name": "", "section": "technical", "language": "",
                 "question": f"Вопрос {index} о профессии", "reference": "Проверяемый ожидаемый ответ",
                 "source_kind": "manual", "source_url": ""} for index in range(3)]
        scenario = build_scenario(SimpleNamespace(root=ROOT), None,
                                  {"id": "custom:test", "title": "Аналитик", "track_id": None},
                                  {"grade": "Junior", "region": "", "currency": "RUR",
                                   "desired_salary": None, "target_company": ""}, [], question_bank=bank)
        self.assertEqual(len(scenario["questions"]), 5)
        self.assertEqual(sum(q.get("source_kind") == "manual" for q in scenario["questions"]), 3)

    def test_express_and_realistic_modes_keep_feedback_until_completion(self):
        goal = {"grade": "Junior", "region": "", "currency": "RUR", "desired_salary": None,
                "target_company": ""}
        scenario = build_scenario(SimpleNamespace(root=ROOT), None,
                                  {"id": "track:python", "title": "Python-разработчик", "track_id": "python"},
                                  goal, [], format="express", feedback_mode="realistic")
        self.assertEqual(len(scenario["questions"]), 3)
        self.assertEqual(sum(stage["question_count"] for stage in scenario["scenario_plan"]["stages"]), 3)
        scenario.update(id="session", goal_id="goal", revision=0, started_at="today", updated_at="today")
        scenario["questions"][0].update(answer="Ответ", score=80, feedback="Подробная оценка")
        scenario["index"] = 1
        self.assertIsNone(public_session(scenario)["answers"][0]["feedback"])
        scenario["status"] = "completed"
        self.assertEqual(public_session(scenario)["answers"][0]["feedback"], "Подробная оценка")
        hr_only = build_scenario(SimpleNamespace(root=ROOT), None,
                                 {"id": "track:python", "title": "Python-разработчик", "track_id": "python"},
                                 goal, [], sections=["hr"])
        self.assertTrue(all(item["kind"] == "hr" for item in hr_only["questions"]))

    def test_weak_topic_retake_prioritizes_previous_topic(self):
        profession = {"id": "track:python", "title": "Python-разработчик", "track_id": "python"}
        goal = {"grade": "Junior", "region": "", "currency": "RUR", "desired_salary": None,
                "target_company": ""}
        first = build_scenario(SimpleNamespace(root=ROOT), None, profession, goal, [])
        focus = next(item["topic"] for item in first["questions"] if item["kind"] == "technical")
        retake = build_scenario(SimpleNamespace(root=ROOT), None, profession, goal, [],
                                format="weak_topics", focus_topics=[focus])
        self.assertEqual(retake["focus_topics"], [focus])
        self.assertTrue(all(item["topic"] == focus for item in retake["questions"]))
        self.assertIn(focus, retake["scenario_plan"]["basis"])
        mini = build_scenario(SimpleNamespace(root=ROOT), None, profession, goal, [],
                              format="weak_topics", focus_topics=[focus], strict_focus=True,
                              sections=["technical"])
        self.assertTrue(all(item["kind"] == "technical" and item["topic"] == focus
                            for item in mini["questions"]))
        with self.assertRaisesRegex(ValueError, "нет вопросов"):
            build_scenario(SimpleNamespace(root=ROOT), None, profession, goal, [],
                           format="weak_topics", focus_topics=["Отсутствующая тема"], strict_focus=True)

    def test_retake_prefers_unseen_questions_and_reuses_when_needed(self):
        profession = {"id": "track:python", "title": "Python-разработчик", "track_id": "python"}
        goal = {"grade": "Junior", "region": "", "currency": "RUR", "desired_salary": None,
                "target_company": ""}
        cards = [Card(question=f"Вопрос по теме {index}", reference="Эталонный ответ", topic="Тема")
                 for index in range(4)]
        with patch("server.interview_scenarios._track_cards", return_value=(cards, [])):
            fresh = build_scenario(SimpleNamespace(root=ROOT), None, profession, goal, [],
                                   format="weak_topics", focus_topics=["Тема"], strict_focus=True,
                                   exclude_questions=[cards[0].question])
        self.assertEqual(len(fresh["questions"]), 3)
        self.assertNotIn(cards[0].question, [item["card"]["question"] for item in fresh["questions"]])
        with patch("server.interview_scenarios._track_cards", return_value=(cards[:3], [])):
            fallback = build_scenario(SimpleNamespace(root=ROOT), None, profession, goal, [],
                                      format="weak_topics", focus_topics=["Тема"], strict_focus=True,
                                      exclude_questions=[cards[0].question])
        self.assertEqual(len(fallback["questions"]), 3)
        self.assertIn(cards[0].question, [item["card"]["question"] for item in fallback["questions"]])

    def test_company_stages_are_shown_only_when_profile_contains_source_data(self):
        profession = {"id": "track:python", "title": "Python-разработчик", "track_id": "python"}
        goal = {"grade": "Junior", "region": "", "currency": "RUR", "desired_salary": None,
                "target_company": "Example"}
        profile = {"name": "Example", "stages": ["HR", "Технический этап"],
                   "source_kind": "employer", "source_url": "https://example.org/careers"}
        scenario = build_scenario(SimpleNamespace(root=ROOT), None, profession, goal, [], company_profile=profile)
        self.assertEqual(scenario["scenario_plan"]["company_context"]["stages"], profile["stages"])
        self.assertEqual(scenario["scenario_plan"]["company_context"]["source_url"], profile["source_url"])
        empty = build_scenario(SimpleNamespace(root=ROOT), None, profession, goal, [],
                               company_profile={"name": "Example", "stages": []})
        self.assertIsNone(empty["scenario_plan"]["company_context"])

    def test_follow_up_is_persisted_and_second_answer_is_evaluated_with_history(self):
        class FakeEvaluator:
            def __init__(self):
                self.calls = []

            def evaluate(self, _card, answer, history=None, **kwargs):
                self.calls.append((answer, history, kwargs))
                if not kwargs["is_follow_up"]:
                    return SimpleNamespace(score=55, feedback="Уточните пример.",
                                           follow_up="Какой был измеримый результат?")
                return SimpleNamespace(score=82, feedback="Пример достаточен.", follow_up="")

        with TemporaryDirectory() as temp:
            store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks" / "tracks.json")
            evaluator = FakeEvaluator()
            ctx = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False))
            services = SimpleNamespace(root=ROOT, data_dir=Path(temp), evaluator=lambda _ctx: evaluator)
            app = FastAPI()
            with patch("server.interview_training.InterviewTrainingStore", return_value=store):
                app.include_router(build_router(services, lambda: ctx))
            client = TestClient(app)
            try:
                goal = client.post("/api/interview-training/goals", json={
                    "profession_id": "track:python", "grade": "Junior"}).json()["goal"]
                session = client.post("/api/interview-training/sessions", json={"goal_id": goal["id"]}).json()["session"]
                first = client.post(f"/api/interview-training/sessions/{session['id']}/answers",
                                    json={"answer": "Я ускорил отчёт"}).json()["session"]
                self.assertEqual(first["index"], 0)
                self.assertTrue(first["current_question"]["is_follow_up"])
                self.assertEqual(first["current_question"]["question"], "Какой был измеримый результат?")
                self.assertEqual(first["current_question"]["interim_feedback"], "Уточните пример.")
                self.assertTrue(store.session(1, session["id"])["questions"][0]["awaiting_follow_up"])
                second = client.post(f"/api/interview-training/sessions/{session['id']}/answers",
                                     json={"answer": "Время сократилось на 20%"}).json()["session"]
                self.assertEqual(second["index"], 1)
                self.assertEqual(second["answers"][0]["score"], 82)
                self.assertIn("Время сократилось на 20%", second["answers"][0]["answer"])
                self.assertEqual(evaluator.calls[1][1][0].content, "Я ускорил отчёт")
                self.assertTrue(evaluator.calls[1][2]["is_follow_up"])
            finally:
                store.db.close()

    def test_resume_is_not_copied_into_sessions_and_legacy_snapshots_are_cleaned(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "training.db"
            store = InterviewTrainingStore(path, ROOT / "decks" / "tracks.json")
            goal = store.add_goal(1, "track:python", {"grade": "Junior", "resume_text": "private resume"})
            scenario = build_scenario(SimpleNamespace(root=ROOT), None,
                                      store.get_profession(1, "track:python"), goal, [])
            self.assertNotIn("resume_text", scenario["goal"])
            scenario["goal"]["resume_text"] = "legacy private resume"
            session = store.add_session(1, goal["id"], scenario)
            store.db.execute("PRAGMA user_version = 7")
            store.db.close()
            reopened = InterviewTrainingStore(path, ROOT / "decks" / "tracks.json")
            try:
                self.assertNotIn("resume_text", reopened.session(1, session["id"])["goal"])
                raw = reopened.db.execute("SELECT document FROM training_sessions WHERE id=?", (session["id"],)).fetchone()
                self.assertNotIn("legacy private resume", raw["document"])
            finally:
                reopened.db.close()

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
                self.assertEqual(client.post("/api/interview-training/sessions", json={
                    "goal_id": goal["id"], "format": "weak_topics"}).status_code, 422)
                started = client.post("/api/interview-training/sessions", json={"goal_id": goal["id"]})
                self.assertEqual(started.status_code, 201)
                session = started.json()["session"]
                self.assertEqual(session["status"], "active")
                self.assertNotIn("reference", session["current_question"])
                self.assertEqual(session["current_question"]["started_at"], session["started_at"])
                session_id = session["id"]
                current.user.id = 2
                self.assertEqual(client.get(f"/api/interview-training/sessions/{session_id}").status_code, 404)
                self.assertEqual(client.post(f"/api/interview-training/sessions/{session_id}/answers",
                                             json={"answer": "Чужой ответ"}).status_code, 404)
                current.user.id = 1
                answered = client.post(f"/api/interview-training/sessions/{session_id}/answers",
                                       json={"answer": "Мой проект с измеримым результатом",
                                             "raw_transcript": "Мой проект с измеремым результатом"})
                self.assertEqual(answered.status_code, 200)
                self.assertEqual(answered.json()["session"]["index"], 1)
                self.assertEqual(answered.json()["session"]["answers"][0]["raw_transcript"],
                                 "Мой проект с измеремым результатом")
                store.db.close()
                reopened = InterviewTrainingStore(path, ROOT / "decks" / "tracks.json")
                try:
                    self.assertEqual(reopened.session(1, session_id)["index"], 1)
                    restarted = FastAPI()
                    with patch("server.interview_training.InterviewTrainingStore", return_value=reopened):
                        restarted.include_router(build_router(services, current_ctx))
                    resumed = TestClient(restarted)
                    self.assertEqual(resumed.get(f"/api/interview-training/sessions/{session_id}").json()["session"]["index"], 1)
                    active = resumed.get(f"/api/interview-training/sessions/{session_id}").json()["session"]
                    self.assertEqual(active["current_question"]["started_at"], active["updated_at"])
                    for _ in range(session["total"] - 1):
                        response = resumed.post(f"/api/interview-training/sessions/{session_id}/answers",
                                                json={"answer": "Подробный ответ с примерами"})
                        self.assertEqual(response.status_code, 200)
                    finished = response.json()["session"]
                    self.assertEqual(finished["status"], "completed")
                    self.assertEqual(finished["report"]["score"], 80)
                    self.assertEqual(finished["report"]["questions"][0]["raw_transcript"],
                                     "Мой проект с измеремым результатом")
                    self.assertNotIn("certificate", finished)
                    weak = resumed.post("/api/interview-training/sessions", json={
                        "goal_id": goal["id"], "format": "weak_topics"})
                    self.assertEqual(weak.status_code, 201)
                    self.assertEqual(weak.json()["session"]["format"], "weak_topics")
                    with patch("server.interview_scenarios._track_cards", return_value=(
                        [Card(question="Что проверяет вопрос?", reference="Выбранную тему.", topic="Тема плана")], [])):
                        mini = resumed.post("/api/interview-training/sessions", json={
                            "goal_id": goal["id"], "format": "weak_topics", "focus_topic": "Тема плана",
                            "sections": ["technical"]})
                    self.assertEqual(mini.status_code, 201)
                    self.assertEqual(mini.json()["session"]["focus_topics"], ["Тема плана"])
                    self.assertEqual(mini.json()["session"]["current_question"]["topic"], "Тема плана")
                    self.assertEqual(resumed.post("/api/interview-training/sessions", json={
                        "goal_id": goal["id"], "focus_topic": "Тема плана"}).status_code, 422)
                    self.assertEqual(resumed.post(f"/api/interview-training/sessions/{session_id}/answers",
                                                  json={"answer": "Ещё ответ"}).status_code, 409)
                    created_plan = resumed.post("/api/interview-training/plans", json={
                        "session_id": session_id, "days": 7, "minutes_per_day": 60})
                    self.assertEqual(created_plan.status_code, 201)
                    plan = created_plan.json()["plan"]
                    self.assertTrue(plan["tasks"])
                    self.assertEqual(plan["completed_count"], 0)
                    task_id = plan["tasks"][0]["id"]
                    current.user.id = 2
                    self.assertEqual(resumed.get(f"/api/interview-training/plans/{plan['id']}").status_code, 404)
                    self.assertEqual(resumed.put(f"/api/interview-training/plans/{plan['id']}/tasks/{task_id}",
                                                 json={"done": True}).status_code, 404)
                    current.user.id = 1
                    updated = resumed.put(f"/api/interview-training/plans/{plan['id']}/tasks/{task_id}",
                                          json={"done": True})
                    self.assertEqual(updated.status_code, 200)
                    self.assertEqual(updated.json()["plan"]["completed_count"], 1)
                    current.user.id = 2
                    self.assertEqual(resumed.get("/api/interview-training/statistics").json()["completed_count"], 0)
                    current.user.id = 1
                    self.assertEqual(resumed.get("/api/interview-training/statistics").json()["completed_count"], 1)
                    self.assertEqual(resumed.delete(f"/api/interview-training/goals/{goal['id']}").status_code, 200)
                    self.assertEqual(resumed.get(f"/api/interview-training/sessions/{session_id}").status_code, 404)
                    self.assertEqual(resumed.get(f"/api/interview-training/plans/{plan['id']}").status_code, 404)
                finally:
                    reopened.db.close()
            finally:
                store.db.close()

    def test_code_is_sent_only_to_isolated_worker(self):
        class FakeWorker:
            configured = True

            def __init__(self):
                self.calls = []

            def request(self, method, path, body=None):
                self.calls.append((method, path, body))
                if method == "POST":
                    return {"id": "remote-1"}
                return {"status": "succeeded", "output": "hello", "exit_code": 0, "passed": False}

        with TemporaryDirectory() as temp:
            store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks" / "tracks.json")
            store.add_question(None, {"profession_id": "track:python", "company_name": "", "grade": "",
                "section": "practice", "language": "python", "question": "Напишите функцию на Python.",
                "reference": "Функция возвращает результат.", "source_kind": "manual",
                "source_url": "", "license": "", "checks": ""})
            worker = FakeWorker()
            current = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False))

            def current_ctx():
                return current

            services = SimpleNamespace(root=ROOT, data_dir=Path(temp), evaluator=lambda _ctx:
                                       SimpleNamespace(evaluate=lambda *args, **kwargs:
                                                       SimpleNamespace(score=75, feedback="Проверено")))
            app = FastAPI()
            with patch("server.interview_training.InterviewTrainingStore", return_value=store), \
                 patch("server.interview_training.WorkerClient", return_value=worker):
                app.include_router(build_router(services, current_ctx))
            client = TestClient(app)
            try:
                goal = client.post("/api/interview-training/goals", json={
                    "profession_id": "track:python", "grade": "Junior"}).json()["goal"]
                session = client.post("/api/interview-training/sessions", json={
                    "goal_id": goal["id"], "include_practice": True}).json()["session"]
                while session["status"] == "active" and not session["current_question"]["needs_code"]:
                    session = client.post(f"/api/interview-training/sessions/{session['id']}/answers",
                                          json={"answer": "Подробный ответ"}).json()["session"]
                self.assertEqual(session["status"], "active")
                current.user.id = 2
                self.assertEqual(client.post(f"/api/interview-training/sessions/{session['id']}/code-runs",
                                             json={"code": "print('hello')"}).status_code, 404)
                current.user.id = 1
                response = client.post(f"/api/interview-training/sessions/{session['id']}/code-runs",
                                       json={"code": "print('hello')"})
                self.assertEqual(response.status_code, 201)
                run_id = response.json()["run"]["id"]
                self.assertEqual(worker.calls[0][2]["files"], {"main.py": "print('hello')"})
                result = client.get(f"/api/interview-training/code-runs/{run_id}")
                self.assertEqual(result.json()["run"]["status"], "succeeded")
                self.assertEqual(result.json()["run"]["result"]["output"], "hello")
                answer = client.post(f"/api/interview-training/sessions/{session['id']}/answers",
                                     json={"answer": "print('hello')"})
                self.assertEqual(answer.status_code, 200)
                saved = store.session(1, session["id"])
                self.assertEqual(saved["questions"][session["index"]]["run"]["output"], "hello")
            finally:
                store.db.close()

    def test_curated_checks_run_in_worker_and_stay_hidden_until_realistic_finish(self):
        class FakeWorker:
            configured = True

            def __init__(self):
                self.sent = None
                self.passed = True

            def request(self, method, _path, body=None):
                if method == "POST":
                    self.sent = body
                    return {"id": "remote-check"}
                return {"status": "succeeded" if self.passed else "failed",
                        "output": "hidden test details", "exit_code": 0 if self.passed else 1,
                        "passed": self.passed}

        with TemporaryDirectory() as temp:
            store = InterviewTrainingStore(Path(temp) / "training.db", ROOT / "decks" / "tracks.json")
            store.add_question(None, {"profession_id": "track:python", "company_name": "", "grade": "",
                "section": "practice", "language": "python", "question": "Напишите функцию обработки списка чисел.",
                "reference": "Функция должна корректно обработать пустой список.", "source_kind": "manual",
                "source_url": "", "license": "", "checks": "assert open('main.py').read()"})
            self.assertNotIn("checks", store.questions(1, "track:python")[0])
            self.assertIsNone(store.questions(1, "track:python")[0]["reference"])
            self.assertIn("checks", store.questions(1, "track:python", include_checks=True)[0])
            worker = FakeWorker()
            ctx = SimpleNamespace(user=SimpleNamespace(id=1, is_admin=False))
            services = SimpleNamespace(root=ROOT, data_dir=Path(temp), evaluator=lambda _ctx:
                                       SimpleNamespace(evaluate=lambda *args, **kwargs:
                                                       SimpleNamespace(score=75, feedback="Проверено")))
            app = FastAPI()
            with patch("server.interview_training.InterviewTrainingStore", return_value=store), \
                 patch("server.interview_training.WorkerClient", return_value=worker):
                app.include_router(build_router(services, lambda: ctx))
            client = TestClient(app)
            try:
                goal = client.post("/api/interview-training/goals", json={
                    "profession_id": "track:python", "grade": "Junior"}).json()["goal"]
                session = client.post("/api/interview-training/sessions", json={
                    "goal_id": goal["id"], "include_practice": True,
                    "feedback_mode": "realistic"}).json()["session"]
                while session["status"] == "active" and not session["current_question"]["needs_code"]:
                    session = client.post(f"/api/interview-training/sessions/{session['id']}/answers",
                                          json={"answer": "Мой ответ"}).json()["session"]
                code = "print('solution')"
                response = client.post(f"/api/interview-training/sessions/{session['id']}/code-runs",
                                       json={"code": code})
                self.assertEqual(response.status_code, 201)
                self.assertEqual(worker.sent["action"], "test")
                self.assertIn("AI_ANKI_CHECK_OK:0", worker.sent["checks"])
                run_id = response.json()["run"]["id"]
                checked = client.get(f"/api/interview-training/code-runs/{run_id}").json()["run"]
                self.assertTrue(checked["result"]["details_hidden"])
                self.assertNotIn("output", checked["result"])
                finished = client.post(f"/api/interview-training/sessions/{session['id']}/answers",
                                       json={"answer": code}).json()["session"]
                self.assertEqual(finished["status"], "completed")
                self.assertEqual(finished["report"]["questions"][-1]["run"]["output"], "hidden test details")
                self.assertIn("тесты пройдены", finished["report"]["questions"][-1]["feedback"])
                worker.passed = False
                second = client.post("/api/interview-training/sessions", json={
                    "goal_id": goal["id"], "include_practice": True}).json()["session"]
                while second["status"] == "active" and not second["current_question"]["needs_code"]:
                    second = client.post(f"/api/interview-training/sessions/{second['id']}/answers",
                                         json={"answer": "Мой ответ"}).json()["session"]
                failed_run = client.post(f"/api/interview-training/sessions/{second['id']}/code-runs",
                                         json={"code": code}).json()["run"]
                client.get(f"/api/interview-training/code-runs/{failed_run['id']}")
                failed = client.post(f"/api/interview-training/sessions/{second['id']}/answers",
                                     json={"answer": code}).json()["session"]
                self.assertLessEqual(failed["report"]["questions"][-1]["score"], 59)
                self.assertIn("не пройдены", failed["report"]["questions"][-1]["feedback"])
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
