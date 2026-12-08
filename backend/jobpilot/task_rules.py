"""Versioned task categories, including the distinction between AI integration and training."""
import re
from .matching_legacy import TASKS as LEGACY_TASKS

TASKS = {**LEGACY_TASKS,
    "api": r"\bapis?\b|интеграц|typed contracts|контракт.*api",
    "llm_integration": r"(?:integrat\w*|api\w*|build\w*)[^.\n]{0,70}(?:llm|language model)|llm apis?|structured outputs?|\brag\b|pgvector",
    "model_training": r"train(?:ing|ed)?[^.\n]{0,60}(?:models?|neural|networks?)|training (?:large |language )?models",
    "neural_training": r"train(?:ing|ed)?[^.\n]{0,40}(?:neural|deep learning)|(?:neural|deep learning)[^.\n]{0,30}train",
    "llm_training": r"train(?:ing|ed)?[^.\n]{0,40}(?:LLMs?|large language models?)",
    "fine_tuning": r"fine[ -]?tun(?:ing|ed)",
    "idempotency": r"idempotenc\w*|идемпотент",
    "retries": r"retries|retry (?:policy|policies|logic)|повторн.*попыт",
    "webhooks": r"webhooks?|вебхуки",
    "architecture": r"architecture|architectur\w*|архитектур",
}
COMPILED = {key: re.compile(pattern, re.I) for key, pattern in TASKS.items()}
PRODUCTION = {"testing", "monitoring", "delivery", "caching", "async", "idempotency", "retries", "webhooks"}
OWNERSHIP = {"ownership", "reviews", "mentoring"}


def task_set(text: str) -> set[str]:
    return {key for key, pattern in COMPILED.items() if pattern.search(text)}
