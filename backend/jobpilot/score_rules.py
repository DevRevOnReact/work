"""Versioned arithmetic. Each criterion always has a maximum of ten points."""
from typing import Any
from datetime import datetime
import hashlib
import json

VERSION = "matching-v3.2.1"
EXTRACTION_VERSION = "requirements-v1.0"
CRITERIA = (
    ("availability", "Доступность работы"),
    ("role", "Направление роли"),
    ("stack", "Основной обязательный стек"),
    ("responsibilities", "Основные рабочие задачи"),
    ("experience", "Грейд и релевантный стаж"),
    ("domain", "Тип продукта и доменный опыт"),
    ("ownership", "Уровень ответственности"),
    ("production", "Production-практики"),
    ("communication", "Английский и коммуникация"),
    ("other", "Прочие обязательные требования"),
)
PRIORITY_MIN = 80
PROMISING_MIN = 70
CATEGORY_ORDER = {"priority": 0, "promising": 1, "clarify": 2, "low": 3, "excluded": 4}
YEARS_GAP_COST = 2
EVIDENCE_STRENGTH = {"project_task": 1.0, "skills": .8, "mention": .6}
MIN_DESCRIPTION_WORDS = 40
CONTEXT_DEFAULTS: dict[str, Any] = {"location": "", "search_locations": [], "work_authorization": {},
    "salary_expectation": None, "preferred_work_mode": "remote", "preferred_engagement": "B2B", "legal_answers": {}}


def shared_context_hash(facts: dict[str, Any]) -> str:
    context = {key: facts.get(key) if facts.get(key) is not None else default for key, default in CONTEXT_DEFAULTS.items()}
    return hashlib.sha256(json.dumps(context, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def criterion(key: str, lower: int, upper: int, reason: str, *, evidence: list[Any] | None = None,
              missing: list[str] | None = None, needs: list[str] | None = None) -> dict[str, Any]:
    lower, upper = max(0, min(10, lower)), max(0, min(10, upper))
    upper = max(lower, upper)
    return {"key": key, "label": dict(CRITERIA)[key], "score": lower, "score_min": lower,
            "score_max": upper, "max_score": 10, "status": "scored" if lower == upper else "unknown",
            "reason": reason, "evidence": evidence or [], "missing": missing or [], "needs": needs or []}


def ranking_key(job: dict[str, Any]) -> tuple[Any, ...]:
    e = job.get("explanation", job)
    criteria = e.get("criteria", [])
    scores = {c["key"]: c.get("score_min", c.get("score", 0)) for c in criteria}
    published = job.get("published_at")
    try:
        freshness = (published if isinstance(published, datetime) else datetime.fromisoformat(str(published))).timestamp()
    except (ValueError, TypeError):
        freshness = 0
    return (CATEGORY_ORDER.get(e.get("category", "promising"), 2),
            -e.get("score_min", job.get("score", 0)),
            tuple(-scores.get(key, 0) for key, _ in CRITERIA),
            len(e.get("major_gaps", [])), -e.get("evaluated_criteria", 0),
            -freshness,
            job.get("canonical_url", ""))
