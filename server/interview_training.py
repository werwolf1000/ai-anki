"""Employment interview training API, separate from certification interviews."""
from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from server.interview_training_store import InterviewTrainingStore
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


def build_router(services: AppServices, current_ctx: Callable[..., UserContext]) -> APIRouter:
    router = APIRouter(prefix="/api/interview-training", tags=["interview-training"])
    store = InterviewTrainingStore(services.data_dir / "interview_training.db", services.root / "decks" / "tracks.json")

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

    return router
