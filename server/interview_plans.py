"""Personal study plans linked to existing AI Anki books and card decks."""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone

from server.kb_sources import sources_for_deck
from server.syllabus import get_syllabus


def _match_lesson(topic: str, lessons: list[str]) -> str | None:
    if not topic or topic == "HR" or not lessons:
        return None
    target = topic.casefold().strip()
    for lesson in lessons:
        candidate = lesson.casefold().strip()
        if target == candidate or target in candidate or candidate in target:
            return lesson
    tokens = {part for part in target.replace("/", " ").replace("-", " ").split() if len(part) > 3}
    ranked = [(len(tokens.intersection(lesson.casefold().replace("/", " ").split())), lesson)
              for lesson in lessons]
    score, best = max(ranked, default=(0, None))
    return best if score >= 2 else None


def build_plan(services, session: dict, profession: dict, *, days: int,
               minutes_per_day: int, target_date: str | None = None) -> dict:
    if session["status"] != "completed" or not session.get("report"):
        raise ValueError("План создаётся после завершения тренировки")
    competencies = sorted(session["report"]["competencies"], key=lambda item: item["score"])
    gaps = [item for item in competencies if item["score"] < 70]
    if not gaps:
        gaps = competencies[:2]
    syllabus = get_syllabus(profession.get("book_id")) if profession.get("book_id") else None
    syllabi = [sy for sy in [syllabus, *(get_syllabus(item["id"])
                            for item in profession.get("supplement_books", []))] if sy]
    books = getattr(services, "books", None)
    usage = [0] * (days + 1)
    tasks = []
    today = datetime.now(timezone.utc).date()
    start_date = date.fromisoformat(target_date) - timedelta(days=days - 1) if target_date else today
    if start_date < today:
        raise ValueError("Дата собеседования должна оставлять время на весь выбранный план")

    def add_task(kind: str, title: str, topic: str, estimate: int, earliest: int,
                 *, lesson: str | None = None, deck_id: str | None = None,
                 book_id: str | None = None,
                 materials: list[dict] | None = None, videos: list[dict] | None = None) -> None:
        candidates = list(range(min(days, earliest), days + 1))
        eligible = [day for day in candidates if usage[day] + estimate <= minutes_per_day]
        day = eligible[0] if eligible else min(candidates, key=lambda value: usage[value])
        usage[day] += estimate
        tasks.append({"id": secrets.token_hex(8), "day": day,
                      "date": (start_date + timedelta(days=day - 1)).isoformat(),
                      "kind": kind, "title": title, "topic": topic, "minutes": estimate,
                      "book_id": book_id if lesson else None,
                      "lesson": lesson, "deck_id": deck_id, "materials": materials or [],
                      "videos": videos or [], "done": False, "done_at": None})

    for index, gap in enumerate(gaps[:8]):
        topic = gap["name"]
        lesson = None
        lesson_book = None
        for candidate in syllabi:
            lesson = next((name for name in candidate.lesson_titles()
                           if name.casefold().strip() == topic.casefold().strip()), None)
            if lesson:
                lesson_book = candidate
                break
        if lesson_book is None:
            for candidate in syllabi:
                lesson = _match_lesson(topic, candidate.lesson_titles())
                if lesson:
                    lesson_book = candidate
                    break
        deck_ids = books.deck_ids(lesson_book or syllabus) if books and (lesson_book or syllabus) else {}
        first_day = min(days, 1 + index * 2)
        materials = []
        knowledge = getattr(services, "knowledge", None)
        if knowledge and profession.get("track_id"):
            try:
                sources = sources_for_deck("pro-" + profession["track_id"], profession["title"], profession["track_id"])
                hits = knowledge.get_chunks(knowledge.fts_search(topic, sources, limit=3))
                materials = [{"title": hit["title"], "url": hit["url"]} for hit in hits
                             if str(hit.get("url") or "").startswith("https://")]
            except Exception:  # noqa: BLE001 — local knowledge is optional
                pass
        videos = []
        library = getattr(services, "videos", None)
        if library and lesson_book and lesson:
            try:
                for link in library.links(lesson_book.key, lesson)["pin"][:3]:
                    video = library.get(link["video"])
                    if video:
                        videos.append({"id": link["video"], "title": video["title"], "start": link["start"]})
            except Exception:  # noqa: BLE001 — missing video metadata must not prevent a plan
                pass
        if lesson:
            add_task("lesson", f"Изучить урок «{lesson}»", topic, 25, first_day,
                     lesson=lesson, book_id=lesson_book.id, materials=materials, videos=videos)
        else:
            add_task("review", f"Разобрать ответы по теме «{topic}»", topic, 20, first_day,
                     materials=materials)
        if deck_ids.get("qa"):
            add_task("cards", f"Повторить карточки: {topic}", topic, 15, min(days, first_day + 1),
                     lesson=lesson, book_id=lesson_book.id, deck_id=deck_ids["qa"])
        if deck_ids.get("live") and gap["score"] < 60:
            add_task("practice", f"Выполнить задачу с кодом: {topic}", topic, 30, min(days, first_day + 2),
                     lesson=lesson, book_id=lesson_book.id, deck_id=deck_ids["live"])
        if lesson and deck_ids.get("qa"):
            add_task("mini_interview", f"Мини-собеседование: {topic}", topic, 30,
                     min(days, first_day + 4), lesson=lesson, book_id=lesson_book.id, deck_id=deck_ids["qa"])
        add_task("repeat", f"Повторить тему «{topic}»", topic, 15, min(days, first_day + 7),
                 lesson=lesson, book_id=lesson_book.id if lesson_book else None, deck_id=deck_ids.get("qa"))
    add_task("interview", "Пройти повторное собеседование", "Итог", 45, days)
    tasks.sort(key=lambda item: (item["day"], item["kind"]))
    return {"version": 1, "profession_title": session["profession_title"],
            "goal_id": session["goal_id"], "days": days, "minutes_per_day": minutes_per_day,
            "target_date": target_date, "start_date": start_date.isoformat(), "tasks": tasks,
            "gap_count": len(gaps), "completed_count": 0,
            "note": "План составлен по проверенным ответам. Открытие урока или колоды не отмечает задачу выполненной автоматически."}


def attach_srs_progress(services, ctx, plan: dict, cache: dict | None = None) -> dict:
    """Add current card counts to a response without storing stale progress in the plan."""
    if not hasattr(services, "deck_topics"):
        return plan
    if cache is None:
        cache = {}
    for task in plan["tasks"]:
        deck_id, lesson = task.get("deck_id"), task.get("lesson")
        if not deck_id or not lesson:
            continue
        if deck_id not in cache:
            try:
                cache[deck_id] = {topic["name"]: topic for topic in services.deck_topics(ctx, deck_id)["topics"]}
            except ValueError:
                cache[deck_id] = {}
        topic = cache[deck_id].get(lesson)
        if topic:
            task["srs_state"] = {key: topic[key] for key in ("total", "due", "new", "weak")}
    return plan
