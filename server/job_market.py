"""Conservative market summaries and shared vacancy helpers."""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from html.parser import HTMLParser


class VacancySourceError(ValueError):
    pass


class VacancyRefreshCancelled(VacancySourceError):
    pass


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


_DEVELOPER_ROLE = re.compile(r"разработчик|программист|developer|software engineer|backend|frontend|fullstack|full-stack|back-end|front-end", re.I)
_LANGUAGE_TITLES = {
    "php": re.compile(r"(?<!\w)(?:php\d*(?:\.\d+)?|laravel|symfony|yii2?|bitrix|битрикс)(?!\w)", re.I),
    "python": re.compile(r"(?<!\w)(?:python\d*(?:\.\d+)?|django|fastapi)(?!\w)", re.I),
    "node.js": re.compile(r"(?<!\w)(?:node(?:\.js)?|nodejs|nestjs)(?!\w)", re.I),
    "go": re.compile(r"(?<!\w)(?:go|golang)(?!\w)", re.I),
}


def development_stacks(text: str) -> set[str]:
    return {language for language, pattern in _LANGUAGE_TITLES.items() if pattern.search(text or "")}


def title_matches_profession(vacancy_title: str, profession_title: str) -> bool:
    """Keep language developer tracks focused on development roles in that stack."""
    if not _DEVELOPER_ROLE.search(profession_title):
        return True
    profile = profession_title.casefold()
    patterns = [pattern for language, pattern in _LANGUAGE_TITLES.items()
                if re.search(rf"(?<!\w){re.escape(language)}(?!\w)", profile)]
    return not patterns or bool(_DEVELOPER_ROLE.search(vacancy_title)
                                and any(pattern.search(vacancy_title) for pattern in patterns))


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
