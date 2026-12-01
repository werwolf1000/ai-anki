"""Progress summaries for completed employment interview training sessions."""
from __future__ import annotations

from collections import defaultdict
from statistics import mean


def training_statistics(sessions: list[dict], plans: list[dict]) -> dict:
    completed = sorted((s for s in sessions if s["status"] == "completed" and s.get("report")),
                       key=lambda item: item["started_at"])
    entries = []
    previous_by_goal = {}
    section_scores = defaultdict(list)
    competency_scores = defaultdict(list)
    for session in completed:
        report = session["report"]
        topics = {item["name"] for item in report.get("competencies", [])}
        previous = previous_by_goal.get(session["goal_id"])
        comparison = None
        if previous:
            previous_topics = {item["name"] for item in previous["report"].get("competencies", [])}
            overlap = len(topics & previous_topics) / len(topics | previous_topics) if topics | previous_topics else 0
            same_grade = session["goal"].get("grade") == previous["goal"].get("grade")
            default_weights = {"hr_weight": 1, "technical_weight": 1, "practice_weight": 1}
            same_weights = (report.get("score_weights", default_weights) ==
                            previous["report"].get("score_weights", default_weights))
            similar_coverage = overlap >= 0.5 and abs(len(session["questions"]) - len(previous["questions"])) <= 1
            comparison = {"previous_id": previous["id"], "topic_overlap": round(overlap, 2),
                          "comparable": same_grade and same_weights and similar_coverage,
                          "score_delta": round(report["score"] - previous["report"]["score"], 1)
                          if same_grade and same_weights and similar_coverage else None}
        entry = {"id": session["id"], "goal_id": session["goal_id"],
                 "profession_title": session["profession_title"], "grade": session["goal"].get("grade"),
                 "started_at": session["started_at"], "score": report["score"],
                 "question_count": len(session["questions"]), "topics": sorted(topics),
                 "section_scores": report.get("section_scores", {}), "comparison": comparison}
        entries.append(entry)
        previous_by_goal[session["goal_id"]] = session
        for section, score in report.get("section_scores", {}).items():
            section_scores[section].append(score)
        for item in report.get("competencies", []):
            competency_scores[item["name"]].append(item["score"])
    tasks = [task for plan in plans for task in plan.get("tasks", [])]
    return {"sessions": entries,
            "completed_count": len(entries),
            "average_score": round(mean(item["score"] for item in entries), 1) if entries else None,
            "section_averages": {key: round(mean(values), 1) for key, values in section_scores.items()},
            "competencies": [{"name": key, "average_score": round(mean(values), 1),
                              "session_count": len(values)} for key, values in competency_scores.items()],
            "plan_count": len(plans), "plan_tasks_done": sum(bool(task["done"]) for task in tasks),
            "plan_tasks_total": len(tasks),
            "comparison_note": "Изменение балла показано только при одинаковом грейде и весах оценивания, пересечении проверенных тем не менее 50%."}
