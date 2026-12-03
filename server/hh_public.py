"""Read public HeadHunter search and vacancy pages without using the applicant API."""
from __future__ import annotations

import json
import os
import re
import time
from typing import Callable
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from server.job_market import VacancyRefreshCancelled, VacancySourceError, inferred_grade, plain_text, title_matches_profession


_VACANCY_PATH = re.compile(r"/vacancy/(\d+)/?")
_EXPERIENCE_IDS = {"нет опыта": "noExperience", "от 1 года до 3 лет": "between1And3",
                   "1–3 года": "between1And3", "1-3 года": "between1And3",
                   "3–6 лет": "between3And6", "3-6 лет": "between3And6",
                   "более 6 лет": "moreThan6"}
_CURRENCIES = {"RUB": "RUR", "RUR": "RUR", "USD": "USD", "EUR": "EUR", "KZT": "KZT", "BYR": "BYR"}
def _vacancy_id(url: str) -> str | None:
    parsed = urlsplit(url)
    match = _VACANCY_PATH.fullmatch(parsed.path)
    return match.group(1) if parsed.scheme == "https" and parsed.hostname in ("hh.ru", "www.hh.ru") and match else None


def _job_posting(soup: BeautifulSoup) -> dict:
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "")
        except (TypeError, ValueError):
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    return {}


def _salary(soup: BeautifulSoup) -> tuple[int | None, int | None, str | None, bool | None]:
    element = soup.select_one('[data-qa="vacancy-salary"]')
    if element is None:
        return None, None, None, None
    text = element.get_text(" ", strip=True).casefold()
    values = [tag.get("value", "") for tag in element.select("data[value]")]
    amounts = [int(value) for value in values if value.isdigit()]
    currency = next((_CURRENCIES[value] for value in values if value in _CURRENCIES), None)
    if not currency:
        currency = "RUR" if "₽" in text else "USD" if "$" in text else "EUR" if "€" in text else None
    if len(amounts) >= 2:
        lower, upper = amounts[:2]
    elif amounts and re.search(r"\bдо\b", text) and not re.search(r"\bот\b", text):
        lower, upper = None, amounts[0]
    else:
        lower, upper = (amounts[0] if amounts else None), None
    gross = True if "до вычета" in text else False if "на руки" in text else None
    return lower, upper, currency, gross


def parse_vacancy_page(html: str, card: dict) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    posting = _job_posting(soup)
    description = posting.get("description") or ""
    if not isinstance(description, str):
        description = ""
    if not description:
        element = soup.select_one('[data-qa="vacancy-description"]')
        description = element.decode_contents() if element else ""
    organization = posting.get("hiringOrganization") or {}
    if not isinstance(organization, dict):
        organization = {}
    location = posting.get("jobLocation") or {}
    if isinstance(location, list):
        location = location[0] if location else {}
    address = location.get("address") or {} if isinstance(location, dict) else {}
    if not isinstance(address, dict):
        address = {}
    experience_element = soup.select_one('[data-qa="vacancy-experience"]')
    experience = experience_element.get_text(" ", strip=True) if experience_element else card.get("experience", "")
    experience_id = _EXPERIENCE_IDS.get(experience.casefold().removeprefix("опыт "), "")
    skills = sorted({element.get_text(" ", strip=True) for element in soup.select('[data-qa="skills-element"]')
                     if element.get_text(" ", strip=True)}, key=str.casefold)
    lower, upper, currency, gross = _salary(soup)
    title = posting.get("title") or card["title"]
    canonical = f"https://hh.ru/vacancy/{card['external_id']}"
    return {
        "source": "hh", "external_id": card["external_id"], "title": title,
        "employer": organization.get("name") or card.get("employer", ""),
        "employer_id": None,
        "region": address.get("addressLocality") or card.get("region", ""),
        "region_id": card.get("region_id"),
        "schedule": card.get("schedule", ""), "employment": "",
        "experience": experience, "experience_id": experience_id,
        "grade": inferred_grade(title, experience_id), "grade_inferred": True,
        "salary_from": lower, "salary_to": upper, "currency": currency, "gross": gross,
        "requirements": "", "responsibilities": "", "description": plain_text(description),
        "skills": skills, "published_at": posting.get("datePosted"),
        "url": canonical, "source_url": canonical,
    }


class HeadHunterPublicSource:
    id = "hh"
    BASE = "https://hh.ru"

    def __init__(self, session: requests.Session | None = None, *, user_agent: str | None = None,
                 delay: float = 0.4):
        self.session = session or requests.Session()
        self.user_agent = user_agent or os.environ.get("AI_ANKI_HH_USER_AGENT", "AI-Anki/2.0 (vacancy search)")
        self.delay = delay

    def _get(self, path: str, params: dict | None = None) -> str:
        headers = {"User-Agent": self.user_agent, "Accept": "text/html"}
        for attempt in range(3):
            try:
                response = self.session.get(self.BASE + path, params=params, headers=headers, timeout=15)
            except requests.RequestException as exc:
                if attempt == 2:
                    raise VacancySourceError("Публичные страницы HH недоступны. Повторите позже.") from exc
                time.sleep(attempt + 1)
                continue
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(attempt + 1)
                continue
            if response.status_code in (403, 429):
                raise VacancySourceError("HH ограничил доступ к публичным страницам. Откройте HH в браузере и повторите позже.")
            if response.status_code >= 400:
                raise VacancySourceError(f"Публичная страница HH вернула HTTP {response.status_code}.")
            destination = urlsplit(getattr(response, "url", self.BASE + path))
            if destination.hostname not in ("hh.ru", "www.hh.ru") or "/captcha" in destination.path:
                raise VacancySourceError("HH требует проверку в браузере. Автоматическая загрузка остановлена.")
            return response.text
        raise VacancySourceError("Публичные страницы HH недоступны. Повторите позже.")

    def fetch(self, profession: dict, *, limit: int = 40,
              on_progress: Callable[[int, int], None] | None = None,
              should_cancel: Callable[[], bool] | None = None) -> tuple[list[dict], int]:
        if "hh" not in profession.get("sources", []):
            raise VacancySourceError("HeadHunter не выбран как источник для профессии.")
        queries = [query.strip() for query in (profession.get("search_queries") or [profession["title"]])
                   if query.strip()][:5]
        if not queries:
            raise VacancySourceError("Добавьте поисковый запрос для профессии.")
        region = (profession.get("region") or "").strip()
        vacancies: dict[str, dict] = {}
        found = 0
        for query in queries:
            for page in range(min(5, (limit + 19) // 20)):
                if should_cancel and should_cancel():
                    raise VacancyRefreshCancelled("Обновление отменено пользователем")
                if len(vacancies) >= limit:
                    break
                params = {"text": query, "page": page, "per_page": 20,
                          "order_by": "publication_time", "search_field": "name"}
                if region.isdigit():
                    params["area"] = region
                soup = BeautifulSoup(self._get("/search/vacancy", params), "html.parser")
                cards = soup.select('[data-qa="vacancy-serp__vacancy"]')
                if not cards:
                    empty = soup.select_one('[data-qa="empty-vacancy-search-block"]')
                    page_text = soup.get_text(" ", strip=True).replace("\xa0", " ").casefold()
                    if page == 0 and not empty and not any(word in page_text
                                                             for word in ("ничего не найдено", "ничего не нашлось", "вакансий не найдено")):
                        raise VacancySourceError("Не удалось прочитать результаты поиска HH. Возможно, изменился формат страницы.")
                    break
                found += len(cards)
                for element in cards:
                    if should_cancel and should_cancel():
                        raise VacancyRefreshCancelled("Обновление отменено пользователем")
                    title = element.select_one('[data-qa="serp-item__title"]')
                    external_id = _vacancy_id(title.get("href", "")) if title else None
                    if not external_id or external_id in vacancies:
                        continue
                    name = title.get_text(" ", strip=True)
                    if not title_matches_profession(name, profession["title"]):
                        continue
                    if any(word.casefold() in name.casefold() for word in profession.get("excluded_words", [])
                           if word.strip()):
                        continue
                    employer = element.select_one('[data-qa="vacancy-serp__vacancy-employer-text"]')
                    address = element.select_one('[data-qa="vacancy-serp__vacancy-address"]')
                    card_region = address.get_text(" ", strip=True) if address else ""
                    if region and not region.isdigit() and region.casefold() not in card_region.casefold():
                        continue
                    experience = element.select_one('[data-qa^="vacancy-serp__vacancy-work-experience"]')
                    card = {"external_id": external_id, "title": name,
                            "employer": employer.get_text(" ", strip=True) if employer else "",
                            "region": card_region, "region_id": region if region.isdigit() else None,
                            "experience": experience.get_text(" ", strip=True) if experience else "",
                            "schedule": "Удалённо" if element.select_one('[data-qa="vacancy-label-work-schedule-remote"]') else ""}
                    if self.delay:
                        time.sleep(self.delay)
                    try:
                        html = self._get(f"/vacancy/{external_id}")
                    except VacancySourceError as exc:
                        if "HTTP 404" in str(exc) or "HTTP 410" in str(exc):
                            continue
                        raise
                    vacancies[external_id] = parse_vacancy_page(html, card)
                    if on_progress:
                        on_progress(len(vacancies), limit)
                    if len(vacancies) >= limit:
                        break
                if len(cards) < 20:
                    break
                if self.delay:
                    time.sleep(self.delay)
        if should_cancel and should_cancel():
            raise VacancyRefreshCancelled("Обновление отменено пользователем")
        return list(vacancies.values()), found
