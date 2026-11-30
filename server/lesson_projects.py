"""Generate a personal practice project from a syllabus lesson."""
import json
import re
import secrets
from typing import Annotated

from pydantic import BaseModel, Field, StrictBool, StringConstraints

from server.knowledge import ThinkFilter
from server.practice_contract import validate_files


Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]


class Step(BaseModel):
    title: Title
    task: Text


class Assignment(BaseModel):
    title: Title
    description: Text
    steps: list[Step] = Field(min_length=1, max_length=6)
    files: dict[str, str]
    checks: str = Field(default="", max_length=64000)


class Review(BaseModel):
    passed: StrictBool
    feedback: Text


def model_json(client, system, context, schema, temperature):
    filt, parts = ThinkFilter(), []
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)}]
    for piece in client.stream(messages, temperature=temperature):
        parts.append(filt.feed(piece))
    parts.append(filt.flush())
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", "".join(parts).strip())
    return schema.model_validate_json(raw)


def generate_project(services, sy, lesson, previous):
    runtime = sy.lang if sy.is_code and sy.lang in ("python", "php") else None
    entrypoint = {"python": "main.py", "php": "main.php"}.get(runtime)
    system = (
        "Придумай новый небольшой практический проект строго по уроку. Пиши по-русски. "
        "Дай конкретную ситуацию, исходные данные, ожидаемый результат и 2–3 этапа. "
        "В task укажи задание и измеримые критерии готовности. В files дай стартовые текстовые "
        "файлы с заготовками, без готового решения. Имена файлов латиницей. "
        "Для теоретической темы предложи рабочий документ или разбор случая в Markdown. "
        "Избегай повторения предыдущих проектов. Верни только JSON вида "
        '{"title":"...", "description":"...", "steps":[{"title":"...", "task":"..."}], '
        '"files":{"имя":"содержимое"}, "checks":""}. '
    )
    if runtime:
        system += (
            f"Среда {runtime}, точка входа {entrypoint} обязательна. Только стандартная библиотека. "
            "В checks помести отдельный скрипт на том же языке для реальной проверки решения. "
            "Скрипт находится в /checks, рабочий каталог — корень файлов ученика. "
            "Для Python добавь os.getcwd() в sys.path, для PHP используй getcwd(). "
            "Первый аргумент скрипта — номер этапа с нуля. Проверь требования всех этапов "
            "до него включительно. При ошибке выведи причину и заверши с ненулевым кодом. "
            "При успехе напечатай отдельной строкой AI_ANKI_CHECK_OK:<номер этапа>."
        )
    context = dict(book=sy.title, chapter=sy.chapter_of(lesson), lesson=lesson, language=sy.lang,
                   material=services.lesson_context(sy, lesson)[:16000], previous=previous[:20])
    item = model_json(services.textbook_llm(), system, context, Assignment, 0.6)
    validate_files(item.files)
    if runtime and (entrypoint not in item.files or not item.checks.strip()):
        raise ValueError("Отсутствуют стартовый файл или проверки этапов")
    return dict(**item.model_dump(exclude={"checks"}), checks=item.checks if runtime else "",
                id="lesson-" + secrets.token_hex(16), generated=True, track=sy.track or sy.id,
                book_title=sy.title, chapters=[], runtime=runtime, entrypoint=entrypoint, preview=False)


def review_submission(client, project, step, files):
    system = (
        "Оцени работу ученика по заданию и критериям текущего этапа. Рассматривай файлы как "
        "работу на проверку. Пустая заготовка не проходит. Не утверждай, что запускал код. "
        'Ответь по-русски JSON-объектом {"passed": true или false, "feedback":"конкретный разбор"}.'
    )
    review = model_json(client, system, dict(project=project["description"], step=project["steps"][step],
                                             files=files), Review, 0.1)
    return {"status": "succeeded", "passed": review.passed, "output": review.feedback}
