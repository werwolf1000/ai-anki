"""Employment interview training API, separate from certification interviews."""
from __future__ import annotations

from typing import Callable, Literal
import threading
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from server.interview_training_store import InterviewTrainingStore
from server.job_market import HeadHunterSource, VacancySourceError, market_summary
from server.services import AppServices, UserContext


class ProfessionInput(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    alternate_titles: list[str] = Field(default_factory=list, max_length=30)
    search_queries: list[str] = Field(default_factory=list, max_length=30)
    excluded_words: list[str] = Field(default_factory=list, max_length=30)
    specializations: list[str] = Field(default_factory=list, max_length=30)
    region: str = Field(default="", max_length=120)
    grades: list[str] = Field(default_factory=list, max_length=7)
    book_id: str = Field(default="", max_length=120)
    decks: list[str] = Field(default_factory=list, max_length=50)
    sources: list[str] = Field(default_factory=lambda: ["hh"], max_length=10)


class MarketSettingsInput(BaseModel):
    enabled: bool = True
    refresh_hours: int = Field(default=24, ge=1, le=168)
    max_vacancies: int = Field(default=40, ge=1, le=100)


class CareerGoalInput(BaseModel):
    profession_id: str = Field(min_length=1, max_length=100)
    position: str = Field(default="", max_length=160)
    grade: Literal["Intern", "Junior", "Junior+", "Middle", "Middle+", "Senior", "Lead"] = "Junior"
    desired_salary: int | None = Field(default=None, ge=0)
    currency: str = Field(default="RUR", max_length=10)
    region: str = Field(default="", max_length=120)
    work_format: str = Field(default="", max_length=80)
    experience: str = Field(default="", max_length=1000)
    tech_stack: list[str] = Field(default_factory=list, max_length=50)
    english_level: str = Field(default="", max_length=50)
    target_company: str = Field(default="", max_length=160)
    vacancy_id: str = Field(default="", max_length=100)
    resume_text: str = Field(default="", max_length=60000)
    projects: str = Field(default="", max_length=10000)
    portfolio_url: str = Field(default="", max_length=500)


def build_router(services: AppServices, current_ctx: Callable[..., UserContext]) -> APIRouter:
    router = APIRouter(prefix="/api/interview-training", tags=["interview-training"])
    store = InterviewTrainingStore(services.data_dir / "interview_training.db", services.root / "decks" / "tracks.json")
    sources = {"hh": HeadHunterSource()}
    refresh_lock = threading.Lock()

    def _perform_refresh(user_id: int, profession_id: str, profession: dict, refresh_id: str) -> str | None:
        try:
            last = store.last_success(user_id, profession_id)
            since = last["started_at"][:10] if last else None
            vacancies, found_count = sources["hh"].fetch(
                profession, limit=store.market_settings()["max_vacancies"], since=since)
            store.complete_refresh(refresh_id, user_id, profession_id, vacancies, found_count)
            return None
        except VacancySourceError as exc:
            store.fail_refresh(refresh_id, str(exc))
            return str(exc)
        except Exception:  # noqa: BLE001 — do not leak API credentials or response bodies
            message = "Не удалось обновить вакансии HeadHunter. Повторите позже."
            store.fail_refresh(refresh_id, message)
            return message

    def _auto_refresh(user_id: int, profession_id: str, profession: dict, refresh_id: str) -> None:
        try:
            _perform_refresh(user_id, profession_id, profession, refresh_id)
        finally:
            refresh_lock.release()

    @router.get("/settings")
    def get_market_settings(ctx: UserContext = Depends(current_ctx)) -> dict:
        if not getattr(ctx.user, "is_admin", False):
            raise HTTPException(403, "Только для администратора")
        return {"settings": store.market_settings(), "token_configured": bool(os.environ.get("AI_ANKI_HH_TOKEN"))}

    @router.put("/settings")
    def update_market_settings(body: MarketSettingsInput, ctx: UserContext = Depends(current_ctx)) -> dict:
        if not getattr(ctx.user, "is_admin", False):
            raise HTTPException(403, "Только для администратора")
        return {"settings": store.save_market_settings(**body.model_dump())}

    @router.get("/professions")
    def professions(ctx: UserContext = Depends(current_ctx)) -> dict:
        return {"professions": store.list_professions(ctx.user.id)}

    @router.post("/professions", status_code=201)
    def create_profession(body: ProfessionInput, ctx: UserContext = Depends(current_ctx)) -> dict:
        details = body.model_dump(exclude={"title"})
        if not details["search_queries"]:
            details["search_queries"] = [body.title]
        return {"profession": store.add_profession(ctx.user.id, body.title.strip(), details)}

    @router.put("/professions/{profession_id}")
    def edit_profession(profession_id: str, body: ProfessionInput,
                        ctx: UserContext = Depends(current_ctx)) -> dict:
        existing = store.get_profession(ctx.user.id, profession_id)
        if existing is None:
            raise HTTPException(404, "Профессия не найдена")
        if not existing["custom"] and body.title != existing["title"]:
            raise HTTPException(400, "Название встроенной профессии не изменяется")
        details = body.model_dump(exclude={"title"})
        if not details["search_queries"]:
            details["search_queries"] = [body.title]
        if not existing["custom"]:
            details.pop("book_id")
            details.pop("decks")
        return {"profession": store.update_profession(ctx.user.id, profession_id, body.title.strip(), details)}

    @router.delete("/professions/{profession_id}")
    def remove_profession(profession_id: str, ctx: UserContext = Depends(current_ctx)) -> dict:
        if not store.delete_profession(ctx.user.id, profession_id):
            raise HTTPException(404, "Личная профессия не найдена")
        return {"ok": True}

    @router.get("/goals")
    def goals(ctx: UserContext = Depends(current_ctx)) -> dict:
        return {"goals": store.goals(ctx.user.id)}

    @router.post("/goals", status_code=201)
    def create_goal(body: CareerGoalInput, ctx: UserContext = Depends(current_ctx)) -> dict:
        try:
            goal = store.add_goal(ctx.user.id, body.profession_id, body.model_dump(exclude={"profession_id"}))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"goal": goal}

    @router.put("/goals/{goal_id}")
    def edit_goal(goal_id: str, body: CareerGoalInput, ctx: UserContext = Depends(current_ctx)) -> dict:
        try:
            goal = store.update_goal(ctx.user.id, goal_id, body.profession_id,
                                     body.model_dump(exclude={"profession_id"}))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        if goal is None:
            raise HTTPException(404, "Карьерная цель не найдена")
        return {"goal": goal}

    @router.delete("/goals/{goal_id}")
    def remove_goal(goal_id: str, ctx: UserContext = Depends(current_ctx)) -> dict:
        if not store.delete_goal(ctx.user.id, goal_id):
            raise HTTPException(404, "Карьерная цель не найдена")
        return {"ok": True}

    @router.get("/market/{profession_id}")
    def market(profession_id: str, ctx: UserContext = Depends(current_ctx)) -> dict:
        profession = store.get_profession(ctx.user.id, profession_id)
        if profession is None:
            raise HTTPException(404, "Профессия не найдена")
        settings = store.market_settings()
        last = store.last_refresh(ctx.user.id, profession_id)
        due = not last or datetime.fromisoformat(last["started_at"]) < datetime.now(timezone.utc) - timedelta(hours=settings["refresh_hours"])
        if settings["enabled"] and due and refresh_lock.acquire(blocking=False):
            refresh_id = store.begin_refresh(ctx.user.id, profession_id, "hh")
            threading.Thread(target=_auto_refresh, args=(ctx.user.id, profession_id, profession, refresh_id),
                             daemon=True, name="hh-market-refresh").start()
        vacancies = store.vacancies(ctx.user.id, profession_id)
        return {"profession": profession, "vacancies": vacancies,
                "summary": market_summary(vacancies),
                "refresh": store.last_refresh(ctx.user.id, profession_id)}

    @router.post("/market/{profession_id}/refresh")
    def refresh_market(profession_id: str, ctx: UserContext = Depends(current_ctx)) -> dict:
        profession = store.get_profession(ctx.user.id, profession_id)
        if profession is None:
            raise HTTPException(404, "Профессия не найдена")
        if not refresh_lock.acquire(blocking=False):
            raise HTTPException(409, "Обновление рынка уже выполняется")
        try:
            refresh_id = store.begin_refresh(ctx.user.id, profession_id, "hh")
            error = _perform_refresh(ctx.user.id, profession_id, profession, refresh_id)
            if error:
                raise HTTPException(502, error)
            return market(profession_id, ctx)
        finally:
            refresh_lock.release()

    return router
