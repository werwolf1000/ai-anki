"""Official vacancy-source adapter and conservative market summaries."""
from __future__ import annotations

import os
import re
import statistics
import time
from collections import Counter, defaultdict
from html.parser import HTMLParser
from typing import Callable, Protocol

import requests


class VacancySourceError(ValueError):
    pass


class VacancyRefreshCancelled(VacancySourceError):
    pass


class VacancySource(Protocol):
    id: str

    def fetch(self, profession: dict, *, limit: int = 40, since: str | None = None,
              on_progress: Callable[[int, int], None] | None = None,
              should_cancel: Callable[[], bool] | None = None) -> tuple[list[dict], int]: ...


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def plain_text(html: str | None) -> str:
    parser = _PlainText()
    parser.feed(html or "")
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


SKILL_ALIASES = {"js": "JavaScript", "javascript": "JavaScript", "typescript": "TypeScript",
                 "ts": "TypeScript", "python 3": "Python", "postgres": "PostgreSQL",
                 "postgresql": "PostgreSQL", "k8s": "Kubernetes"}


def normalize_skills(items: list[dict]) -> list[str]:
    skills = {}
    for item in items or []:
        name = str(item.get("name") or "").strip()
        if name:
            normal = SKILL_ALIASES.get(name.casefold(), name)
            skills[normal.casefold()] = normal
    return sorted(skills.values(), key=str.casefold)


def inferred_grade(title: str, experience: str) -> str | None:
    value = title.casefold()
    for pattern, grade in ((r"\b(intern|стаж[её]р)\b", "Intern"),
                           (r"\b(junior\+|младший\+)\b", "Junior+"),
                           (r"\b(junior|джун|младший)\b", "Junior"),
                           (r"\b(middle\+|мидл\+)\b", "Middle+"),
                           (r"\b(middle|мидл)\b", "Middle"),
                           (r"\b(senior|сеньор|старший)\b", "Senior"),
                           (r"\b(lead|ведущий|тимлид)\b", "Lead")):
        if re.search(pattern, value):
            return grade
    return {"noExperience": "Junior", "between1And3": "Junior+",
            "between3And6": "Middle", "moreThan6": "Senior"}.get(experience)


def normalize_hh_vacancy(item: dict, detail: dict | None = None) -> dict:
    detail = detail or {}
    salary = item.get("salary") or detail.get("salary") or {}
    experience = (item.get("experience") or {}).get("id", "")
    snippet = item.get("snippet") or {}
    return {
        "source": "hh", "external_id": str(item["id"]), "title": item.get("name") or "",
        "employer": (item.get("employer") or {}).get("name") or "",
        "employer_id": (item.get("employer") or {}).get("id"),
        "region": (item.get("area") or {}).get("name") or "",
        "region_id": (item.get("area") or {}).get("id"),
        "schedule": (item.get("schedule") or {}).get("name") or "",
        "employment": (item.get("employment") or {}).get("name") or "",
        "experience": (item.get("experience") or {}).get("name") or "",
        "experience_id": experience,
        "grade": inferred_grade(item.get("name") or "", experience), "grade_inferred": True,
        "salary_from": salary.get("from"), "salary_to": salary.get("to"),
        "currency": salary.get("currency"), "gross": salary.get("gross"),
        "requirements": plain_text(snippet.get("requirement")),
        "responsibilities": plain_text(snippet.get("responsibility")),
        "description": plain_text(detail.get("description")),
        "skills": normalize_skills(detail.get("key_skills") or []),
        "published_at": item.get("published_at"), "url": item.get("alternate_url"),
        "source_url": item.get("url"),
    }


class HeadHunterSource:
    id = "hh"
    BASE = "https://api.hh.ru"

    def __init__(self, session: requests.Session | None = None, *, user_agent: str | None = None,
                 token: str | None = None, delay: float = 0.15):
        self.session = session or requests.Session()
        self.user_agent = user_agent or os.environ.get("AI_ANKI_HH_USER_AGENT", "AI-Anki/2.0 (interview training)")
        self.token = token if token is not None else os.environ.get("AI_ANKI_HH_TOKEN", "")
        self.delay = delay

    def _get(self, path: str, params: dict | None = None) -> dict:
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        for attempt in range(3):
            try:
                response = self.session.get(self.BASE + path, params=params, headers=headers, timeout=15)
            except requests.RequestException as exc:
                if attempt == 2:
                    raise VacancySourceError("HeadHunter недоступен. Повторите обновление позже.") from exc
                time.sleep(attempt + 1)
                continue
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                try:
                    retry_after = float(response.headers.get("Retry-After", 0))
                except ValueError:
                    retry_after = 0
                time.sleep(min(10, max(attempt + 1, retry_after)))
                continue
            if response.status_code in (403, 429):
                raise VacancySourceError("HeadHunter ограничил доступ к API. Проверьте токен и лимиты; CAPTCHA обходить нельзя.")
            if response.status_code >= 400:
                raise VacancySourceError(f"HeadHunter вернул ошибку HTTP {response.status_code}.")
            try:
                return response.json()
            except ValueError as exc:
                raise VacancySourceError("HeadHunter вернул некорректный ответ.") from exc
        raise VacancySourceError("HeadHunter недоступен. Повторите обновление позже.")

    def _area_id(self, region: str) -> str | None:
        if not region.strip():
            return None
        if region.strip().isdigit():
            return region.strip()
        result = self._get("/suggests/areas", {"text": region.strip()})
        matches = [item for item in result.get("items", []) if item.get("text", "").casefold() == region.strip().casefold()]
        if len(matches) != 1:
            raise VacancySourceError(f"Регион «{region}» не найден однозначно в справочнике HeadHunter.")
        return str(matches[0]["id"])

    def fetch(self, profession: dict, *, limit: int = 40, since: str | None = None,
              on_progress: Callable[[int, int], None] | None = None,
              should_cancel: Callable[[], bool] | None = None) -> tuple[list[dict], int]:
        if "hh" not in profession.get("sources", []):
            raise VacancySourceError("HeadHunter не выбран как источник для профессии.")
        area_id = self._area_id(profession.get("region") or "")
        queries = profession.get("search_queries") or [profession["title"]]
        queries = [q.strip() for q in queries if q.strip()][:5]
        if not queries:
            raise VacancySourceError("Добавьте поисковый запрос для профессии.")
        found = 0
        vacancies: dict[str, dict] = {}
        for query in queries:
            if should_cancel and should_cancel():
                raise VacancyRefreshCancelled("Обновление отменено пользователем")
            if len(vacancies) >= limit:
                break
            params = {"text": query, "per_page": min(50, limit), "page": 0,
                      "order_by": "publication_time"}
            if area_id:
                params["area"] = area_id
            if since:
                params["date_from"] = since
            result = self._get("/vacancies", params)
            found += int(result.get("found") or 0)
            for item in result.get("items", []):
                if should_cancel and should_cancel():
                    raise VacancyRefreshCancelled("Обновление отменено пользователем")
                if len(vacancies) >= limit:
                    break
                external_id = str(item.get("id") or "")
                if not external_id or external_id in vacancies:
                    continue
                if any(word.casefold() in (item.get("name") or "").casefold()
                       for word in profession.get("excluded_words", []) if word.strip()):
                    continue
                if self.delay:
                    time.sleep(self.delay)
                detail = self._get(f"/vacancies/{external_id}")
                vacancies[external_id] = normalize_hh_vacancy(item, detail)
                if on_progress:
                    on_progress(len(vacancies), limit)
        if should_cancel and should_cancel():
            raise VacancyRefreshCancelled("Обновление отменено пользователем")
        return list(vacancies.values()), found


def _percentile(values: list[float], fraction: float) -> float:
    values = sorted(values)
    position = fraction * (len(values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    return round(values[lower] + (values[upper] - values[lower]) * (position - lower), 2)


def market_summary(vacancies: list[dict]) -> dict:
    grouped: dict[tuple, list[tuple[float, float]]] = defaultdict(list)
    grouped_by_grade: dict[tuple, list[tuple[float, float]]] = defaultdict(list)
    skills = Counter()
    companies = Counter()
    grades = Counter()
    regions = Counter()
    experience = Counter()
    grade_skills: dict[str, Counter] = defaultdict(Counter)
    analyzed_skills = Counter()
    analyzed_count = 0
    for vacancy in vacancies:
        companies[vacancy.get("employer") or "Не указана"] += 1
        regions[vacancy.get("region") or "Не указан"] += 1
        experience[vacancy.get("experience") or "Не указан"] += 1
        if vacancy.get("grade"):
            grades[vacancy["grade"]] += 1
        explicit_skills = set(vacancy.get("skills") or [])
        skills.update(explicit_skills)
        if vacancy.get("grade"):
            grade_skills[vacancy["grade"]].update(explicit_skills)
        analysis = vacancy.get("ai_analysis")
        if isinstance(analysis, dict):
            analyzed_count += 1
            analyzed_skills.update(set(analysis.get("skills") or []))
        lower, upper = vacancy.get("salary_from"), vacancy.get("salary_to")
        if lower is not None and upper is not None and lower <= upper and vacancy.get("currency") and vacancy.get("gross") is not None:
            key = (vacancy["currency"], vacancy.get("region") or "", vacancy["gross"])
            grouped[key].append((lower, upper))
            if vacancy.get("grade"):
                grouped_by_grade[key + (vacancy["grade"],)].append((lower, upper))
    salaries = []
    for key, ranges in grouped.items():
        midpoints = [(lower + upper) / 2 for lower, upper in ranges]
        salaries.append({"currency": key[0], "region": key[1], "gross": key[2], "sample_size": len(ranges),
                         "minimum": min(lower for lower, _ in ranges),
                         "maximum": max(upper for _, upper in ranges),
                         "median": statistics.median(midpoints),
                         "p25": _percentile(midpoints, .25), "p75": _percentile(midpoints, .75),
                         "confidence": "низкая" if len(ranges) < 10 else "средняя" if len(ranges) < 30 else "высокая"})
    dates = [v["published_at"] for v in vacancies if v.get("published_at")]
    grade_salaries = []
    for key, ranges in grouped_by_grade.items():
        midpoints = [(low + high) / 2 for low, high in ranges]
        grade_salaries.append({"currency": key[0], "region": key[1], "gross": key[2], "grade": key[3],
                               "sample_size": len(ranges), "median": statistics.median(midpoints),
                               "p25": _percentile(midpoints, .25), "p75": _percentile(midpoints, .75),
                               "confidence": "низкая" if len(ranges) < 10 else "средняя" if len(ranges) < 30 else "высокая"})
    return {"vacancy_count": len(vacancies), "salary_count": sum(len(values) for values in grouped.values()),
            "period_start": min(dates) if dates else None, "period_end": max(dates) if dates else None,
            "skills": [{"name": name, "count": count,
                        "percent": round(100 * count / len(vacancies), 1) if vacancies else 0}
                       for name, count in skills.most_common(20)],
            "companies": [{"name": name, "count": count} for name, count in companies.most_common(20)],
            "grades": dict(grades), "regions": dict(regions), "experience": dict(experience),
            "grade_skills": [{"grade": grade, "sample_size": grades[grade],
                              "skills": [{"name": name, "count": count} for name, count in counter.most_common(5)]}
                             for grade, counter in grade_skills.items()],
            "analyzed_count": analyzed_count,
            "analyzed_skills": [{"name": name, "count": count} for name, count in analyzed_skills.most_common(20)],
            "salary_groups": sorted(salaries, key=lambda item: -item["sample_size"]),
            "grade_salary_groups": sorted(grade_salaries, key=lambda item: -item["sample_size"]),
            "salary_method": "Медиана и процентили рассчитаны по середине вилки с двумя границами; группы разделены по валюте, региону и налоговому режиму.",
            "insufficient_data": len(vacancies) < 10}
