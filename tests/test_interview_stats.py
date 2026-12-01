"""Progress comparisons require comparable grade and topic coverage."""
import unittest

from server.interview_stats import training_statistics


def session(session_id, grade, score, topics):
    return {"id": session_id, "goal_id": "goal", "status": "completed", "started_at": session_id,
            "profession_title": "Python-разработчик", "goal": {"grade": grade},
            "questions": [{} for _ in topics],
            "report": {"score": score, "section_scores": {"technical": score},
                       "competencies": [{"name": topic, "score": score} for topic in topics]}}


class InterviewStatsTest(unittest.TestCase):
    def test_comparison_requires_same_grade_and_topic_overlap(self):
        stats = training_statistics([
            session("2026-01-01", "Junior", 50, ["Python", "SQL"]),
            session("2026-01-02", "Junior", 70, ["Python", "SQL"]),
            session("2026-01-03", "Middle", 80, ["Python", "SQL"]),
        ], [{"tasks": [{"done": True}, {"done": False}]}])
        self.assertEqual(stats["completed_count"], 3)
        self.assertEqual(stats["sessions"][1]["comparison"]["score_delta"], 20)
        self.assertFalse(stats["sessions"][2]["comparison"]["comparable"])
        self.assertIsNone(stats["sessions"][2]["comparison"]["score_delta"])
        self.assertEqual((stats["plan_tasks_done"], stats["plan_tasks_total"]), (1, 2))

    def test_sparse_coverage_is_not_compared(self):
        stats = training_statistics([
            session("2026-01-01", "Junior", 50, ["Python", "SQL"]),
            session("2026-01-02", "Junior", 90, ["Docker", "Kubernetes"]),
        ], [])
        self.assertFalse(stats["sessions"][1]["comparison"]["comparable"])

    def test_changed_scoring_weights_are_not_compared(self):
        old = session("2026-01-01", "Junior", 50, ["Python", "SQL"])
        new = session("2026-01-02", "Junior", 70, ["Python", "SQL"])
        new["report"]["score_weights"] = {"hr_weight": 1, "technical_weight": 2,
                                            "practice_weight": 1}
        comparison = training_statistics([old, new], [])["sessions"][1]["comparison"]
        self.assertFalse(comparison["comparable"])
        self.assertIsNone(comparison["score_delta"])


if __name__ == "__main__":
    unittest.main()
