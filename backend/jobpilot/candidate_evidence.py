"""Resume evidence with source spans and independently calculated experience."""
import calendar
import hashlib
import re
from functools import lru_cache
from datetime import UTC, date, datetime
from typing import Any

from .domain import SKILL_ALIASES, _detected

MONTHS = {name.casefold(): i for i in range(1, 13) for name in (
    calendar.month_name[i], calendar.month_abbr[i])}
DATE_TOKEN = r"(?:(?:[A-Za-z]{3,9}\s+)?(?:19|20)\d{2}(?:[-/.](?:0?[1-9]|1[0-2]))?|(?:0?[1-9]|1[0-2])[/.](?:19|20)\d{2}|present|current|now|настоящее время|н\.\s*в\.)"
PERIOD = re.compile(r"(?<!\w)(" + DATE_TOKEN + r")\s*(?:–|—|-|\bto\b)\s*(" + DATE_TOKEN + r")(?!\w)", re.I)
ACTION = re.compile(r"built|developed|implemented|integrated|shipped|delivered|designed|optimized|maintained|created|led|owned|mentored|reviewed|managed|trained|fine.tuned|разработ|реализ|внедр|интегр|оптимиз|делал|добавил", re.I)


def _date(value: str, current: date, end: bool = False) -> tuple[date, str]:
    if re.fullmatch(r"present|current|now|настоящее время|н\.\s*в\.", value, re.I):
        return current, "day"
    year = re.search(r"(?:19|20)\d{2}", value)
    assert year is not None
    y = int(year[0])
    month = next((v for k, v in MONTHS.items() if re.search(r"\b" + k + r"\b", value, re.I)), None)
    numeric = re.search(r"\d{4}[-/.](\d{1,2})|^(\d{1,2})[/.]\d{4}", value)
    if numeric:
        month = int(next(g for g in numeric.groups() if g))
    return date(y, month or (12 if end else 1), calendar.monthrange(y, month or 12)[1] if end else 1), "month" if month else "year"


def union_days(intervals: list[tuple[date, date]]) -> int:
    merged: list[list[date]] = []
    for start, end in sorted(intervals):
        if end < start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return sum((end - start).days + 1 for start, end in merged)


def extract_evidence(text: str, filename: str = "", at: datetime | None = None) -> dict[str, Any]:
    stamp = (at or datetime.now(UTC)).replace(hour=0, minute=0, second=0, microsecond=0)
    return _extract_evidence(text, filename, stamp)


@lru_cache(maxsize=48)
def _extract_evidence(text: str, filename: str, at: datetime) -> dict[str, Any]:
    from .resumes import _recognized
    current = (at or datetime.now(UTC)).date()
    source_hash = hashlib.sha256(text.encode()).hexdigest()
    lines = text.splitlines()
    periods: list[dict[str, Any]] = []
    skills: dict[str, list[dict[str, Any]]] = {}
    tasks: dict[str, list[dict[str, Any]]] = {}
    section = "summary"
    context = ""
    period: dict[str, Any] | None = None
    for index, line in enumerate(lines):
        line = line.strip()
        if not line:
            continue
        label = line.rstrip(":").casefold()
        if label in {"skills", "technical skills", "technical expertise", "навыки", "languages", "education",
                     "experience", "work experience", "professional experience", "employment", "employment history", "career history", "опыт работы",
                     "projects", "selected projects", "personal projects", "проекты", "summary", "profile"}:
            section, context, period = label, "", None
            continue
        m = PERIOD.search(line)
        if m:
            start, start_precision = _date(m[1], current)
            end, end_precision = _date(m[2], current, True)
            end = min(end, current)
            # Dates in education or a personal project never create commercial tenure.
            commercial = bool(re.search(r"experience|employment|опыт работы", section))
            role_text = line[:m.start()].strip(" ,|–—-") or context or (lines[index - 1] if index else "")
            period = {"start": start.isoformat(), "end": end.isoformat(), "quote": line,
                      "line": index + 1, "context": role_text, "commercial": commercial,
                      "precision": "year" if "year" in (start_precision, end_precision) else "month"}
            if start <= end <= current:
                periods.append(period)
            context = role_text
        elif (not ACTION.search(line) and len(line) < 150 and
              re.search(r"engineer|developer| at |\||company|project|проект|разработчик", line, re.I)):
            context = line
        kind = "project_task" if ACTION.search(line) else "skills" if "skill" in section or section == "навыки" else "mention"
        from .task_rules import task_set
        if not re.search(r"(?:no|without|lack of|not).*?(?:experience|knowledge)|want to learn|планирую изучить|нет.*опыта", line, re.I):
            for task in task_set(line):
                tasks.setdefault(task, []).append({"source": filename or "selected resume", "source_hash": source_hash,
                    "line": index + 1, "quote": line, "kind": kind, "project_or_employer": context or None,
                    "period": period, "commercial": period["commercial"] if period else None})
        for skill in sorted(_detected(line, SKILL_ALIASES)):
            if not _recognized(line, SKILL_ALIASES[skill]):
                continue
            # A task has provenance, but the whole employment interval is not a technology's duration.
            exact = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|лет|года?)\s*(?:of |with |using |in )?" +
                              "(?:" + "|".join(re.escape(a) for a in SKILL_ALIASES[skill]) + ")", line, re.I)
            skill_years = float(exact[1]) if exact else None
            skills.setdefault(skill, []).append({
                "source": filename or "selected resume", "source_hash": source_hash, "line": index + 1,
                "quote": line, "project_or_employer": context or None, "task": line if kind == "project_task" else None,
                "period": period, "duration_years": skill_years,
                "duration_kind": "explicit_lower_bound" if exact and "+" in exact[0] else "explicit" if exact else "unknown",
                "kind": kind, "commercial": period["commercial"] if period else None,
            })
    commercial_intervals = [(date.fromisoformat(p["start"]), date.fromisoformat(p["end"]))
                            for p in periods if p["commercial"]]
    days = union_days(commercial_intervals)
    stated = re.search(r"(\d+(?:[.,]\d+)?)\+?\s*(?:years?|лет|года?)\s+(?:of\s+)?"
                       r"(?:(?:professional|commercial|software|engineering)\s+){0,3}(?:experience|опыта)", text, re.I)
    total = days / 365.2425 if days else float(stated[1].replace(",", ".")) if stated else None
    stated_years = float(stated[1].replace(",", ".")) if stated else None
    statement_exceeds = bool(days and stated_years is not None and total is not None and stated_years > total + .2)
    direction_years = {}
    direction_kinds = {}
    for direction, pattern in {"frontend": r"front[ -]?end", "fullstack": r"full[ -]?stack", "backend": r"back[ -]?end",
                               "applied_ai": r"applied ai|ai engineer|llm engineer"}.items():
        found = [(date.fromisoformat(p["start"]), date.fromisoformat(p["end"])) for p in periods
                 if p["commercial"] and re.search(pattern, p["context"], re.I)]
        direction_years[direction] = round(union_days(found) / 365.2425, 2) if found else None
        direction_kinds[direction] = "lower_bound" if found else "unknown"
    software_intervals = [(date.fromisoformat(p["start"]), date.fromisoformat(p["end"])) for p in periods
                          if p["commercial"] and re.search(r"software|front[ -]?end|back[ -]?end|full[ -]?stack|developer|разработчик|программист", p["context"], re.I)]
    software_years = round(union_days(software_intervals) / 365.2425, 2) if software_intervals else (
        stated_years if stated and re.search(r"software|engineering|developer|разработ", text[:1200], re.I) else None)
    return {"version": "resume-evidence-v1", "source": filename, "source_hash": source_hash,
            "calculated_at": current.isoformat(), "skills": skills, "tasks": tasks, "periods": periods,
            "experience": {"total_years": round(total, 2) if total is not None else None,
                           "software_years": software_years,
                           "stated_years": stated_years, "stated_quote": stated[0] if stated else None,
                           "statement_exceeds_listed": statement_exceeds,
                           "total_kind": "lower_bound" if statement_exceeds else "dated_intervals" if days else "lower_bound" if stated and "+" in stated[0] else "explicit" if stated else "unknown",
                           "method": "union_of_employment_intervals" if days else "explicit_statement" if stated else "unknown",
                           "precision": "year" if any(p["precision"] == "year" for p in periods if p["commercial"]) else "month",
                           "direction_years": direction_years, "direction_duration_kind": direction_kinds,
                           "source_periods": periods}}
