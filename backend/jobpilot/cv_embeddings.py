"""Bounded, process-local semantic index. Only fingerprints and unit vectors are cached."""

import hashlib
import math
import re
from collections import OrderedDict
from threading import Lock
from time import monotonic
from typing import Any

import httpx

from .config import settings
from .cv_role import role_terms
from .domain import JobInput

MODEL = "all-minilm:22m"
ENDPOINT = "http://cv-embed:11434/api/embed"
_cache: OrderedDict[str, tuple[float, ...]] = OrderedDict()
_lock = Lock()


def _unit(row: list[float]) -> tuple[float, ...]:
    norm = math.hypot(*row)
    if len(row) != 384 or not math.isfinite(norm) or norm < 1e-9:
        raise ValueError("Invalid MiniLM vector")
    return tuple(x / norm for x in row)


def _vectors(texts: list[str]) -> list[tuple[float, ...]]:
    keys = [hashlib.sha256(text.encode()).hexdigest() for text in texts]
    if not _lock.acquire(timeout=2):
        raise TimeoutError
    try:
        missing = {key: text for key, text in zip(keys, texts, strict=True) if key not in _cache}
        deadline = monotonic() + 12
        if missing:
            items = list(missing.items())
            with httpx.Client(trust_env=False, follow_redirects=False) as client:
                for i in range(0, len(items), 16):
                    left = deadline - monotonic()
                    if left <= 0:
                        raise TimeoutError
                    batch = items[i : i + 16]
                    result = client.post(
                        ENDPOINT,
                        json={
                            "model": MODEL,
                            "input": [s for _, s in batch],
                            "keep_alive": "30m",
                            "options": {"num_thread": 1},
                        },
                        timeout=min(left, 6),
                    )
                    result.raise_for_status()
                    rows = result.json()["embeddings"]
                    if not isinstance(rows, list) or len(rows) != len(batch):
                        raise ValueError("Invalid batch")
                    for (key, _), row in zip(batch, rows, strict=True):
                        _cache[key] = _unit(row)
        result_rows = [_cache[k] for k in keys]
        for key in keys:
            _cache.move_to_end(key)
        return result_rows
    finally:
        while len(_cache) > 1024:
            _cache.popitem(last=False)
        _lock.release()


def rank(job: JobInput, rows: list[dict[str, Any]], stats: dict) -> dict[str, float]:
    stats.update(mode="topics", indexed=0)
    if not settings().cv_local_embeddings or not rows:
        return {}
    brief = " ".join(job.description.split())
    terms = [t.skill for t in role_terms(job) if t.modality == "required"][:15]
    queries = [job.title[:120] + " " + " ".join(terms)]
    queries.extend(
        s[:500]
        for s in re.split(r"(?<=[.!?])\s+|[•]", brief[:4800])
        if len(s.split()) >= 4 and not re.search(r"salary|benefits|equal opportunity|apply now", s, re.I)
    )
    queries = queries[:7]
    corpus = rows[:200]
    docs = [
        " ".join(str(row.get(k, "")) for k in ("text", "project", "problem", "architecture", "integration"))[
            :800
        ]
        for row in corpus
    ]
    try:
        vectors = _vectors(queries + docs)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, TimeoutError, OverflowError) as exc:
        stats["fallback"] = type(exc).__name__
        return {}
    scores: dict[str, float] = {}
    for row, vector in zip(corpus, vectors[len(queries) :], strict=True):
        similarities = [sum(x * y for x, y in zip(vector, q, strict=True)) for q in vectors[: len(queries)]]
        value = 0.25 * similarities[0] + 0.75 * max(similarities)
        scores[row["text"]] = max(round(value, 4), scores.get(row["text"], 0.0))
    stats.update(mode="hybrid", model=MODEL, indexed=len(scores), dimensions=384, queries=len(queries))
    return scores
