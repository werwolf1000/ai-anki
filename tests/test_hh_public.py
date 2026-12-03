"""Public HH page parser tests use local HTML fixtures, not the live site."""
import unittest

from server.hh_public import HeadHunterPublicSource, parse_vacancy_page
from server.job_market import VacancyRefreshCancelled, VacancySourceError


def search_card(number, title="PHP-разработчик", region="Москва"):
    return f'''<article data-qa="vacancy-serp__vacancy">
      <a data-qa="serp-item__title" href="https://hh.ru/vacancy/{number}?query=PHP">{title}</a>
      <span data-qa="vacancy-serp__vacancy-employer-text">Работодатель</span>
      <span data-qa="vacancy-serp__vacancy-address">{region}</span>
      <span data-qa="vacancy-serp__vacancy-work-experience-between3And6">Опыт 3-6 лет</span>
    </article>'''


DETAIL = '''<html><script type="application/ld+json">{
  "@type":"JobPosting","title":"Senior PHP-разработчик",
  "datePosted":"2026-12-03T10:00:00+03:00",
  "description":"<p>Разработка на PHP и SQL.</p>",
  "hiringOrganization":{"name":"Компания"},
  "jobLocation":{"address":{"addressLocality":"Москва"}}
}</script>
<div data-qa="vacancy-salary"><span>от <data value="200000">200 000</data>
  до <data value="300000">300 000</data> <data value="RUB">₽</data> за месяц, на руки</span></div>
<span data-qa="vacancy-experience">3–6 лет</span>
<li data-qa="skills-element">PHP</li><li data-qa="skills-element">SQL</li>
</html>'''


class FakeResponse:
    def __init__(self, text, status=200, url="https://hh.ru/search/vacancy"):
        self.text = text
        self.status_code = status
        self.url = url


class FakeSession:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, *, params, headers, timeout):
        self.calls.append((url, params, headers))
        return next(self.responses)


class PublicHeadHunterTest(unittest.TestCase):
    def test_parses_public_search_and_structured_vacancy(self):
        session = FakeSession([FakeResponse(search_card(123)),
                               FakeResponse(DETAIL, url="https://hh.ru/vacancy/123")])
        source = HeadHunterPublicSource(session, user_agent="AI-Anki tests", delay=0)
        progress = []
        vacancies, found = source.fetch({"title": "PHP", "search_queries": ["PHP"],
                                         "sources": ["hh"], "region": "Москва"}, on_progress=lambda *args: progress.append(args))
        self.assertEqual(found, 1)
        self.assertEqual(len(vacancies), 1)
        self.assertEqual(vacancies[0]["external_id"], "123")
        self.assertEqual(vacancies[0]["employer"], "Компания")
        self.assertEqual(vacancies[0]["description"], "Разработка на PHP и SQL.")
        self.assertEqual(vacancies[0]["salary_from"], 200000)
        self.assertEqual(vacancies[0]["salary_to"], 300000)
        self.assertEqual(vacancies[0]["currency"], "RUR")
        self.assertIs(vacancies[0]["gross"], False)
        self.assertEqual(vacancies[0]["skills"], ["PHP", "SQL"])
        self.assertEqual(vacancies[0]["grade"], "Senior")
        self.assertEqual(progress, [(1, 40)])
        self.assertEqual(len(session.calls), 2)
        self.assertNotIn("Authorization", session.calls[0][2])
        self.assertEqual(session.calls[0][1]["text"], "PHP")
        self.assertEqual(session.calls[0][1]["search_field"], "name")

    def test_php_developer_rejects_unrelated_search_results(self):
        search = "".join((
            search_card(1, "Специалист по информационной безопасности (Linux)"),
            search_card(2, "SEO-специалист / интернет-маркетолог"),
            search_card(3, "PHP-разработчик"),
            search_card(4, "Senior Backend Developer (PHP)"),
        ))
        session = FakeSession([FakeResponse(search),
                               FakeResponse(DETAIL, url="https://hh.ru/vacancy/3"),
                               FakeResponse(DETAIL, url="https://hh.ru/vacancy/4")])
        vacancies, found = HeadHunterPublicSource(session, delay=0).fetch(
            {"title": "PHP-разработчик", "search_queries": ["PHP-разработчик"], "sources": ["hh"]})
        self.assertEqual(found, 4)
        self.assertEqual([item["external_id"] for item in vacancies], ["3", "4"])
        self.assertEqual(len(session.calls), 3)

    def test_rejects_non_hh_vacancy_links_without_fetching_them(self):
        session = FakeSession([FakeResponse(search_card(123).replace("hh.ru/vacancy", "evil.test/vacancy"))])
        vacancies, found = HeadHunterPublicSource(session, delay=0).fetch(
            {"title": "PHP", "sources": ["hh"]})
        self.assertEqual((vacancies, found), ([], 1))
        self.assertEqual(len(session.calls), 1)

    def test_reads_next_search_page_up_to_limit(self):
        responses = [FakeResponse("".join(search_card(number) for number in range(1, 21)))]
        responses.extend(FakeResponse(DETAIL, url=f"https://hh.ru/vacancy/{number}") for number in range(1, 21))
        responses.extend([FakeResponse(search_card(21)), FakeResponse(DETAIL, url="https://hh.ru/vacancy/21")])
        session = FakeSession(responses)
        vacancies, found = HeadHunterPublicSource(session, delay=0).fetch(
            {"title": "PHP", "sources": ["hh"]}, limit=21)
        self.assertEqual((len(vacancies), found), (21, 21))
        searches = [params for url, params, _headers in session.calls if url.endswith("/search/vacancy")]
        self.assertEqual([params["page"] for params in searches], [0, 1])

    def test_does_not_follow_captcha_or_silently_accept_changed_markup(self):
        for response in (FakeResponse("CAPTCHA", url="https://hh.ru/account/captcha"),
                         FakeResponse("<html>Unexpected search page</html>")):
            with self.subTest(response=response.text):
                with self.assertRaises(VacancySourceError):
                    HeadHunterPublicSource(FakeSession([response]), delay=0).fetch(
                        {"title": "PHP", "sources": ["hh"]})

    def test_empty_search_is_successful(self):
        session = FakeSession([FakeResponse('<div data-qa="empty-vacancy-search-block">Ничего не нашлось</div>')])
        self.assertEqual(HeadHunterPublicSource(session, delay=0).fetch(
            {"title": "Несуществующая профессия", "sources": ["hh"]}), ([], 0))

    def test_cancelled_refresh_makes_no_request(self):
        session = FakeSession([])
        with self.assertRaises(VacancyRefreshCancelled):
            HeadHunterPublicSource(session, delay=0).fetch(
                {"title": "PHP", "sources": ["hh"]}, should_cancel=lambda: True)
        self.assertEqual(session.calls, [])

    def test_one_sided_salary_stays_out_of_complete_range(self):
        card = {"external_id": "123", "title": "Разработчик", "region": "Москва"}
        detail = DETAIL.replace('от <data value="200000">200 000</data>\n  до ', "до ")
        parsed = parse_vacancy_page(detail, card)
        self.assertIsNone(parsed["salary_from"])
        self.assertEqual(parsed["salary_to"], 300000)


if __name__ == "__main__":
    unittest.main()
