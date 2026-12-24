"""Read-only vacancy review. All targets refer to the current PDF, never model-supplied offsets."""

import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from . import cv_practice, cv_stack, cv_technology
from .cv_assembly import _covered
from .cv_blocks import BlockEdit, describe, edit_blocks
from .cv_brief import tasks
from .cv_chat import Change, Recommendation, _validate, propose
from .cv_direct import UNSAFE
from .cv_focus import NOISE, VacancyFocus, measured_result
from .cv_pdf import Block
from .cv_periods import block_periods, canonical_period
from .cv_review import _tools, interview_issues
from .domain import JobInput
from .evidence import tokens


def requested(instruction: str) -> bool:
    """Distinguish advice from direct edits, pasted reviews and history questions."""
    text = instruction.casefold().strip()
    if len(text) > 600 or re.search(r"^(?:не |don't |do not )|^что исправить\s*[:\n]", text):
        return False
    return bool(re.search(
        r"^(?:пожалуйста[,\s]+)?(?:можешь\s+)?(?:посоветуй|посоветовать|порекомендуй|разбери|оцени|проанализируй|подскажи|подсказать|"
        r"(?:дай|предложи|нужны|покажи|сделай)\s+(?:\w+\s+){0,2}(?:разбор|совет|рекомендац|улучшени|правк)|"
        r"(?:как|что|где|какие|чего|стоит ли)\b.{0,90}?(?:усил|улучш|изменить|поменять|исправ|перепис|"
        r"доработ|раскры|добав|сократ|слаб|лучше|не хватает|не так|посовету|рекоменду)|"
        r"(?:please |can you |could you )?(?:review\b|critique\b|suggest improvements|(?:what|how|where)\b.{0,80}"
        r"(?:improve|strengthen|change|add|missing|rewrite|highlight|weak)))", text,
    ))


class ReviewedEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index: StrictInt = Field(ge=0)
    action: Literal["edit", "after"]
    text: str = Field(min_length=1, max_length=700)


def apply_selected(blocks: list[Block], edits: list[ReviewedEdit], job: JobInput, trace: dict) -> tuple[list[Block], dict]:
    """Use the manual editor's validation and apply from the bottom to preserve original indices."""
    rows = describe(blocks)
    if len({edit.index for edit in edits}) != len(edits) or any(
        e.index >= len(rows) or not rows[e.index].get("generate") for e in edits
    ):
        raise HTTPException(422, "Выберите разные доступные пункты резюме.")
    changes: list[dict] = []
    for edit in sorted(edits, key=lambda e: -e.index):
        command = BlockEdit(action=edit.action, indices=[edit.index], manual=edit.action == "after")
        blocks, result = edit_blocks(blocks, command, edit.text, job, trace)
        if command.manual:
            for change in changes:
                change["index"] += 1
        changes.extend(result["changes"])
    return blocks, {"message": f"Применено правок: {len(changes)}.", "changes": changes[::-1]}


def _sections(text: str) -> set[str]:
    return {name for name, pattern in (
        ("Summary", r"summary|саммари|профил\w*|о себе"),
        ("Technical Skills", r"skills|навык\w*|стек\w*"),
        ("Experience", r"experience|опыт\w*|достижени\w*"),
        ("Selected Projects", r"projects|проект\w*"),
    ) if re.search(rf"\b(?:{pattern})\b", text, re.IGNORECASE)}


def _hint(row: dict) -> str:
    text = row["text"]
    if row["section"] == "Summary":
        return "Начните с целевой роли. Во втором предложении покажите один результат из Experience, который важен для этой вакансии."
    if row["section"] == "Technical Skills":
        return "Вынесите в начало строки инструменты из требований вакансии, которые применяли в проектах. Уберите дубли названий."
    issues = cv_practice.problems(text, source=text)
    if issues:
        return issues[0]
    if measured_result(text):
        return "Сохраните цифры. Уточните, как измеряли результат и с чем сравнивали его после изменения."
    for pattern, hint in (
        (r"cache|caching|кеш|кэш", "Уточните, какие данные кешировали и когда обновляли запись. Как исключали выдачу устаревших данных?"),
        (r"retries|retry|idempoten|повторн", "Укажите, после какого сбоя запускался повтор и как проверяли, что операция не выполнится дважды."),
        (r"queries|index(?:es|ing)?|запрос", "Назовите медленный запрос и причину задержки. Уточните, как проверили изменение плана выполнения."),
        (r"\bapis?\b|endpoint", "Покажите один сценарий запроса. Какие данные принимал API и что происходило при ошибке?"),
        (r"docker|deploy|kubernetes", "Уточните, на каком этапе сборки или выкладки возникала проблема и как проверяли успешный запуск."),
        (r"test|тест", "Укажите конкретную регрессию и проверку, которая ловит её до релиза."),
        (r"event|stream|queue|broker|событи|очеред", "Назовите событие и его потребителя. Что происходило с сообщением при сбое обработки?"),
        (r"form\b|forms\b|checkout", "Уточните, какие данные проверяли и как пользователь мог исправить ошибку без потери ввода."),
        (r"dashboard|render|интерфейс", "Назовите конкретное действие пользователя и объясните, что обновлялось на экране после него."),
    ):
        if re.search(pattern, text, re.IGNORECASE):
            return hint
    return "Уточните, какую часть задачи выполнили лично и какое поведение системы изменилось. Приведите один проверяемый пример."


def _restore(blocks: list[Block], rows: list[dict], indices: list[int], periods: dict[int, str],
             evidence: list[dict], focus: VacancyFocus) -> dict | None:
    """An omitted source bullet can be offered only in its uniquely identified role."""
    for fact in sorted(evidence, key=lambda f: (measured_result(f["text"]), focus.score(f["text"])), reverse=True):
        text = fact["text"]
        if not fact.get("period") or not 1 <= len(text) <= 700 or UNSAFE.search(text) or not focus.score(text):
            continue
        header = fact["employer"].translate(str.maketrans("—–‑", "---"))
        groups = [g for g, period in periods.items() if g >= 0 and blocks[g].text == header
                  and canonical_period(period) == fact["period"]]
        if len(groups) != 1:
            continue
        group = groups[0]
        anchors = [i for i in indices if rows[i]["group"] == group and rows[i]["section"] == "Experience"]
        if not anchors or interview_issues(text) or cv_practice.problems(text, source=text) or cv_technology.validate(text, periods[group]):
            continue
        if any(_covered(text, b.text) or _covered(b.text, text) for b in blocks if b.kind == "bullet"):
            continue
        at = max(anchors, key=lambda i: len(set(tokens(text)) & set(tokens(blocks[i].text))))
        return {"index": at, "action": "after", "text": text,
                "reason": "В исходном резюме за этот период есть ещё один релевантный пример. Верните его отдельным пунктом, чтобы сохранить детали реализации."}
    return None


def _missing_case(job: JobInput, rows: list[dict], indices: list[int], requested_tools: set[str]) -> dict | None:
    """Suggest where to document a missing skill, without asserting that the applicant used it."""
    work = [row["text"] for row in rows if row.get("section") in {"Experience", "Selected Projects"}]
    gaps = cv_stack.gaps(job, "\n".join(work))
    for skill in sorted(gaps, key=lambda name: name not in requested_tools):
        quote = gaps[skill]
        if UNSAFE.search(quote):
            continue
        terms = set(tokens(quote)) - NOISE - {"using", "based", "years", "used", "use"}
        matches = [(len(terms.intersection(tokens(rows[i]["text"]))), i) for i in indices
                   if rows[i]["section"] in {"Experience", "Selected Projects"}]
        overlap, index = max(matches, default=(0, -1))
        if overlap >= 2 or (overlap and skill in requested_tools):
            return {"index": index, "action": "after", "text": "", "requirement": quote,
                    "reason": f"В вакансии упоминается {skill}, а в описании проектов нет примера. "
                              f"Если применяли {skill} здесь, добавьте отдельный кейс. Какую операцию выполняли и что изменилось?"}
    return None


def review(blocks: list[Block], instruction: str, job: JobInput, history: list[dict],
           trace: dict, selection: list[int] | None = None) -> dict:
    rows = describe(blocks)
    sections = _sections(instruction)
    candidates = [i for i, row in enumerate(rows) if row.get("generate")]
    if selection:
        if not set(selection) <= set(candidates) or len(set(selection)) != len(selection):
            raise HTTPException(422, "Проверьте выделение в редакторе.")
        candidates = selection
    elif sections:
        if "Selected Projects" in sections and not any(rows[i]["section"] == "Selected Projects" for i in candidates):
            sections.add("Experience")
        candidates = [i for i in candidates if rows[i]["section"] in sections]
    if not candidates:
        return {"message": "В выбранном разделе нет доступных абзацев. Выберите другой раздел в редакторе.",
                "changes": [], "suggestions": []}
    focus = VacancyFocus(job)
    requested_tools = _tools(instruction)
    periods = block_periods(blocks)

    def rank(i: int) -> tuple:
        text = blocks[i].text
        return (len(_tools(text) & requested_tools), bool(interview_issues(text)), focus.score(text),
                not measured_result(text))

    indices = sorted(candidates, key=rank, reverse=True)
    if not selection and not requested_tools and len(sections) != 1:
        # Long work histories should not crowd out the summary and skills in an overall review.
        best: dict[str, int] = {}
        for i in indices:
            best.setdefault(rows[i]["section"], i)
        indices = list(dict.fromkeys([*best.values(), *indices]))
    indices = indices[:8]
    options: dict[int, dict] = {}
    restored = _restore(blocks, rows, indices, periods, trace["evidence"], focus)
    if restored:
        options[restored["index"]] = restored
    assessment = ""
    try:
        reply = propose(blocks, instruction, job, history, trace, review=indices)
        applied = r"Пропущено правок|правки применены|я (?:изменил|добавил|обновил|исправил)"
        if (20 <= len(reply.message) <= 450 and not UNSAFE.search(reply.message)
                and not re.search(applied, reply.message, re.IGNORECASE)):
            assessment = reply.message.strip()
        for change in reply.changes:
            if not isinstance(change, Recommendation) or len(change.reason.strip()) < 15 or UNSAFE.search(change.reason):
                continue
            if change.index not in options or (selection and change.text):
                options[change.index] = {"index": change.index, "action": "edit", "text": change.text,
                                         "reason": change.reason.strip()}
    except HTTPException as exc:
        if exc.status_code not in {422, 429, 503, 504}:
            raise
        if exc.status_code != 422:
            assessment = "Huihui не ответила. Редактор сверил пункты CV с вакансией по доступным данным."
    if len(options) < 4:
        missing = _missing_case(job, rows, [i for i in indices if i not in options], requested_tools)
        if missing:
            options[missing["index"]] = missing
    # A slow or invalid model must not leave the user with an empty review.
    for i in indices:
        if i in options:
            continue
        row = rows[i]
        if row["section"] in {"Experience", "Selected Projects"}:
            clean = cv_practice.clean_case(row["text"])
            if clean and clean.rstrip(".") != row["text"].rstrip(".") and len(clean) <= 700:
                change = Change(index=i, text=clean)
                try:
                    _validate(change, blocks, {**row, "period": periods.get(row["group"], "")}, None, [])
                except ValueError:
                    continue
                options[i] = {"index": i, "action": "edit", "text": change.text,
                              "reason": "Уберите оценочные слова. Оставьте действие и технические детали, которые можно проверить."}
    reasons = {item["reason"] for item in options.values()}
    for i in indices:
        hint = _hint(rows[i])
        if i not in options and hint not in reasons:
            options[i] = {"index": i, "action": "edit", "text": "", "reason": hint}
            reasons.add(hint)
    suggestions = list(options.values())[:4]
    duties = [line for line in tasks(job, trace["requirements"]) if not UNSAFE.search(line)]
    for item in suggestions:
        if "requirement" in item:
            continue
        terms = set(tokens(blocks[item["index"]].text + " " + item["text"])) - NOISE
        match = max(duties, key=lambda line: len(terms.intersection(tokens(line))), default="")
        if terms.intersection(tokens(match)):
            item["requirement"] = match
    if not assessment:
        assessment = ("Выберите подходящие формулировки или измените их в редакторе."
                      if any(s["text"] for s in suggestions) else
                      "Для точной правки нужны детали проекта. Уточните их в выделенном пункте.")
    return {"message": assessment, "changes": [], "suggestions": suggestions}
