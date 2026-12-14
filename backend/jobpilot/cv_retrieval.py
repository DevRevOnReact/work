"""Small local semantic index and bounded, public engineering reference lookup."""

from __future__ import annotations

import math
import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from time import time

import httpx
from bs4 import BeautifulSoup

from .cv_role import role_terms
from .domain import JobInput

# Each concept is a sparse vector dimension. Matching a concept improves
# retrieval only: it never attests to a specific tool, product or version.
TOPICS = {
    "server-tools": (
        r"mcp servers?|registerTool",
        "Register an MCP tool with an input schema and dispatch validated arguments to its handler.",
        "https://modelcontextprotocol.io/docs/develop/build-server",
        "mcp-server",
    ),
    "provider-stream": (
        r"streaming|streamed|streamtext|tool.call deltas",
        "Collect argument fragments by tool call ID and parse them only after the stream completes.",
        "https://ai-sdk.dev/docs/ai-sdk-core/generating-text",
        "ai-sdk",
    ),
    "tool-execution": (
        r"tool calls?|function calling|tool execution",
        "Validate call arguments against a schema and correlate the tool result with its call ID.",
        "https://ai-sdk.dev/docs/ai-sdk-core/tools-and-tool-calling",
        "function-calling",
    ),
    "model-evals": (
        r"evals?\b|evaluat|regression suite",
        "Replay labelled tool-use cases and compare selected tools and arguments with expected calls.",
        "https://www.promptfoo.dev/docs/intro/",
        "llm-evaluation",
    ),
    "typed-tests": (
        r"typescript.{0,50}test|vitest|jest\b",
        "Mock provider responses in TypeScript tests and assert how the handler processes partial results.",
        "https://ai-sdk.dev/docs/ai-sdk-core/testing",
        "vitest",
    ),
    "ui-state": (
        r"react|editor|draft|undo|state management|stale|race condition",
        "Identify the state transition and which late response is ignored.",
        "https://react.dev/reference/react/useEffect",
        "react",
    ),
    "requests": (
        r"tanstack|react query|cancell?ation|abortsignal|deduplicat|redundant requests",
        "Distinguish request cancellation from deduplication and cached reads.",
        "https://github.com/TanStack/query/blob/main/docs/framework/react/guides/query-cancellation.md",
        "tanstack-query",
    ),
    "rendering": (
        r"render|performance|code splitting|interactive|latency|load time|bundle|next\.js",
        "Relate the rendering change to the exact observed timing or user interaction.",
        "https://web.dev/learn/performance/code-split-javascript",
        "nextjs",
    ),
    "contract": (
        r"fastapi|pydantic|typed|schema|validat|structured outputs?|request body",
        "State what is validated against the contract and how invalid input is handled.",
        "https://fastapi.tiangolo.com/tutorial/body-nested-models/",
        "fastapi",
    ),
    "recovery": (
        r"stripe|idempoten|retr(?:y|ies)|payment|replay|duplicates|resume interrupted|resilien",
        "Identify the retried operation, approval boundary and duplicate prevention mechanism.",
        "https://stripe.com/blog/idempotency",
        "idempotency",
    ),
    "access": (
        r"postgres|sql|reporting|filter|pagination|access control|permission|authoriz",
        "Distinguish parameter binding from row visibility. Specify who can access each result.",
        "https://www.postgresql.org/docs/current/ddl-rowsecurity.html",
        "postgresql",
    ),
    "retrieval": (
        r"pgvector|retriev|vector search|semantic search|\brag\b|embedding|similarity",
        "Name the records retrieved and who consumes them. Retrieval alone does not imply generation.",
        "https://github.com/pgvector/pgvector",
        "pgvector",
    ),
    "tools": (
        r"agent|assistant|operator.approv|tool call|function call|\bmcp\b",
        "Separate tool invocation, model output, human approval and execution.",
        "https://www.anthropic.com/research/building-effective-agents",
        "ai-agents",
    ),
    "classification": (
        r"classif|catboost|prediction|confidence|ambiguous|unknown label|risk of",
        "Explain the prediction target and handling of ambiguous decisions.",
        "https://catboost.ai/docs/en/concepts/python-reference_catboostclassifier",
        "catboost",
    ),
    "documents": (
        r"ocr|scanned|receipts|invalid rows|column mapping|import|ingestion",
        "Specify the review path for unreadable input and how processing resumes.",
        "https://github.com/tesseract-ocr/tesseract",
        "ocr",
    ),
    "delivery": (
        r"docker|kubernetes|deploy|container|ci/cd|pipeline",
        "Distinguish build, deployment and rollback responsibilities.",
        "https://docs.github.com/en/actions",
        "continuous-integration",
    ),
}


@lru_cache(maxsize=1024)
def concepts(text: str) -> frozenset[str]:
    return frozenset(key for key, (pattern, *_) in TOPICS.items() if re.search(pattern, text, re.IGNORECASE))


def similarity(left: str, right: str) -> float:
    a, b = concepts(left), concepts(right)
    return len(a & b) / math.sqrt(len(a) * len(b)) if a and b else 0.0


@lru_cache(maxsize=96)
def page_topics(url: str, day: int) -> list[str]:
    try:
        with httpx.Client(timeout=2.0, follow_redirects=False, trust_env=False) as client:
            with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                response.raise_for_status()
                data = bytearray()
                for part in response.iter_bytes(8192):
                    data.extend(part)
                    if len(data) >= 131072:
                        break
                parsed = BeautifulSoup(data.decode(errors="ignore"), "html.parser")
                return sorted(concepts(parsed.get_text(" ", strip=True)))
    except (httpx.HTTPError, ValueError):
        return []


@lru_cache(maxsize=96)
def public_lookup(topic: str, day: int) -> dict:
    """Only an internal topic name can leave the server. Never fetch search results."""
    _, _, url, slug = TOPICS[topic]
    result: dict = {"repositories": [], "verified_terms": page_topics(url, day)}
    try:
        with httpx.Client(timeout=2.0, follow_redirects=False, trust_env=False) as client:
            response = client.get(
                "https://api.github.com/search/repositories",
                params={"q": f"topic:{slug} archived:false", "sort": "stars", "per_page": 3},
            )
            response.raise_for_status()
            for row in response.json()["items"][:3]:
                name = row["full_name"]
                if re.fullmatch(r"[\w.-]+/[\w.-]+", name):
                    result["repositories"].append("https://github.com/" + name)
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        result["offline"] = True
    return result


def research(job: JobInput, online: bool, mandatory: tuple[str, ...] = ()) -> list[dict]:
    priorities = [t.skill for t in role_terms(job)]
    topics = list(
        dict.fromkeys(k for text in [*priorities, job.title, job.description] for k in sorted(concepts(text)))
    )[:8]
    topics = list(dict.fromkeys([*mandatory, *topics]))
    remote: dict[str, dict] = {}
    if online and topics:
        from .cv_experience import LIBRARY

        day = int(time() // 86400)
        with ThreadPoolExecutor(max_workers=5) as pool:
            samples = [(r, pool.submit(page_topics, r["url"], day)) for r in LIBRARY["cases"][:2]]
            targets = topics[:max(3, len(mandatory))]
            remote = dict(zip(targets, pool.map(lambda k: public_lookup(k, day), targets)))
            for topic in topics:
                remote[topic] = {
                    **remote.get(topic, {}),
                    "examples": [r for r, result in samples if topic in result.result()],
                }
    return [
        {
            "topic": k,
            "guide": TOPICS[k][1],
            "source": TOPICS[k][2],
            "skills": [s for s in priorities if k in concepts(s)],
            **remote.get(k, {}),
        }
        for k in topics
    ]
