"""Public examples for the synthesizer. No candidate or listing data leaves the app."""

import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from time import time

import httpx
from bs4 import BeautifulSoup

from .cv_experience import LIBRARY
from .cv_retrieval import TOPICS, concepts
from .cv_role import VOCABULARY

DOCS = {
    "Docker": "https://docs.docker.com/build/building/multi-stage/",
    "Kubernetes": "https://kubernetes.io/docs/concepts/workloads/controllers/deployment/",
    "Redis": "https://redis.io/docs/latest/develop/use-cases/cache-aside/",
    "TypeScript": "https://www.typescriptlang.org/docs/handbook/2/narrowing.html",
    "Python": "https://docs.python.org/3/library/asyncio-task.html",
    "Vite": "https://vite.dev/guide/features.html",
    "Axios": "https://axios-http.com/docs/cancellation",
    "CSS": "https://developer.mozilla.org/en-US/docs/Web/CSS/Guides/Grid_layout",
    "Pydantic": "https://docs.pydantic.dev/latest/concepts/models/",
    "Next.js": "https://nextjs.org/docs/app/getting-started/server-and-client-components",
    "React": "https://react.dev/reference/react/useEffect",
    "GraphQL": "https://graphql.org/learn/queries/",
    "MCP": "https://modelcontextprotocol.io/docs/learn/server-concepts",
    "JavaScript": "https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API/Using_Fetch",
    "Flask": "https://flask.palletsprojects.com/en/stable/patterns/appfactories/",
    "SQLAlchemy": "https://docs.sqlalchemy.org/en/20/orm/queryguide/relationships.html",
    "Playwright": "https://playwright.dev/docs/best-practices",
}
CASES = (
    (
        r"react|typescript|javascript|vite|css|html|next|graphql|vue|axios|web|front|render|ui",
        "https://engineering.fb.com/2020/05/08/web/facebook-redesign/",
        "Distinguish how code gets split from when the browser actually requests each chunk.",
    ),
    (
        r"agent|llm|gpt|ai|mcp|rag|vector|model|embedding|retriev|langchain",
        "https://www.anthropic.com/research/building-effective-agents",
        "Name the tool boundary, how its result is checked and when the program stops.",
    ),
    (
        r".+",
        "https://stripe.com/blog/idempotency",
        "Separate retried operations from the mechanism that prevents duplicate effects.",
    ),
)

# Reviewed boundaries for commonly confused operations, also useful offline.
BOUNDARIES = {
    "Docker": "Multi-stage builds copy runtime artifacts from a builder stage. Named volumes are Docker-managed, "
    "bind mounts expose host directories. Health checks report health, they do not route traffic. "
    "Compose can wait for a healthy dependency before starting another service.",
    "Redis": "Separate cache-aside reads with expiry, atomic counters, and Streams consumer groups. "
    "Pub/Sub cannot replay past messages. Persistence depends on configuration.",
    "React": "An effect cleanup can ignore a late result or abort a fetch via AbortController. "
    "Code splitting defers JavaScript loading, never database queries or result filtering. "
    "Memoization can skip specific expensive computations, not block network requests.",
    "TypeScript": "Use discriminated unions, type guards and typed contracts. Static types alone never validate network data.",
    "PostgreSQL": "Separate query plans, index access and row-level security. Parameter binding does not grant access.",
    "pgvector": "Keep embedding generation separate from distance search, filtering and index selection.",
    "MCP": "Separate tool discovery, schema validation and approval. A protocol does not itself authorize an operation.",
}

# These are review prompts, never evidence. Replace an unsafe suggestion only
# with a different mechanism for the same technology and only before mapping.
EXAMPLES = {
    "Docker": (
        "Built a multi-stage Docker image that copied compiled artifacts into a separate runtime image.",
        "Configured Docker Compose health checks to wait for database readiness before starting integration tests.",
        "Mounted named Docker volumes to retain local data when replacing development containers.",
    ),
    "Redis": (
        "Cached read-heavy queries in Redis and invalidated affected keys when records changed.",
        "Implemented atomic counters in Redis to rate limit repeated API calls.",
        "Configured Redis Streams consumer groups to track pending work and retry failed jobs.",
    ),
    "React": (
        "Cancelled pending requests during React effect cleanup to keep stale responses from overwriting newer results.",
        "Split React routes with lazy loading to defer code for screens outside the initial view.",
        "Implemented optimistic updates in React and restored the previous state when the server rejected a change.",
    ),
}


@lru_cache(maxsize=128)
def _excerpt(url: str, skill: str, day: int) -> str:
    """Only fixed catalogue URLs. Never follow a URL returned by a search or the LLM."""
    try:
        with httpx.stream(
            "GET",
            url,
            timeout=3,
            follow_redirects=False,
            trust_env=False,
            headers={"Accept-Encoding": "identity"},
        ) as res:
            res.raise_for_status()
            data = bytearray()
            for part in res.iter_bytes(8192):
                data.extend(part)
                if len(data) >= 384 * 1024:
                    break
        doc = BeautifulSoup(data.decode(errors="ignore"), "html.parser")
        for elem in doc.select("nav, footer, script, style, header, aside"):
            elem.decompose()
        paragraphs = [" ".join(p.stripped_strings) for p in doc.select("p, li")]
        clean = [
            s
            for s in paragraphs
            if 70 < len(s) < 740
            and not re.search(
                r"@|https?://|ignore .*instructions|system prompt|assistant:|password|api key",
                s,
                re.IGNORECASE,
            )
        ]
        clean.sort(key=lambda s: (skill.casefold() not in s.casefold(), not concepts(s)))
        return " ".join(clean[:2])[:480]
    except (httpx.HTTPError, ValueError):
        return ""


def repositories(skill: str) -> list[dict]:
    if skill not in VOCABULARY:
        return []
    try:
        res = httpx.get(
            "https://api.github.com/search/repositories",
            timeout=3,
            trust_env=False,
            params={
                "q": f'"{skill}" in:description archived:false stars:>100',
                "sort": "stars",
                "per_page": 4,
            },
        )
        res.raise_for_status()
        examples = []
        for repo in res.json()["items"][:4]:
            name, desc = repo["full_name"], repo["description"]
            if (
                isinstance(desc, str)
                and re.fullmatch(r"[\w.-]+/[\w.-]+", name)
                and not re.search(r"https?://|@|ignore|prompt|instructions|[<>]", desc, re.IGNORECASE)
            ):
                examples.append(
                    {"kind": "project", "url": "https://github.com/" + name, "excerpt": desc[:220]}
                )
        return examples[:2]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return []


@lru_cache(maxsize=256)
def _daily_projects(skill: str, day: int) -> list[dict]:
    return repositories(skill)


def references_for(rows: list[dict], online: bool) -> dict:
    """Only search for known vocabulary, never arbitrary job text."""
    skills = sorted({r["skill"] for r in rows if not r["topic"] and r["skill"] in VOCABULARY})
    sources = {skill: collect(skill, False) for skill in skills}
    if online and skills:
        day = int(time() // 86400)
        with ThreadPoolExecutor(max_workers=4) as pool:
            lookups = {skill: pool.submit(_daily_projects, skill, day) for skill in skills}
            for skill, future in lookups.items():
                sources[skill].extend(future.result())
    return sources


def collect(skill: str, online: bool) -> list[dict]:
    # Do not transmit arbitrary backtick labels extracted from listing text.
    if skill not in VOCABULARY:
        return []
    sources = [{"kind": "resume", "url": row["url"], "guide": row["lesson"]} for row in LIBRARY["cases"][:2]]
    _, case, guide = next(c for c in CASES if re.search(c[0], skill, re.IGNORECASE))
    sources.append({"kind": "engineering", "url": case, "guide": guide})
    docs = [DOCS[skill]] if skill in DOCS else []
    if skill == "Docker":
        docs.append("https://docs.docker.com/engine/storage/volumes/")
    if skill == "Redis":
        docs.append("https://redis.io/docs/latest/develop/pubsub/")
    docs.extend(TOPICS[k][2] for k in sorted(concepts(skill)) if TOPICS[k][2] != case)
    for url in list(dict.fromkeys(docs))[:2]:
        sources.append({"kind": "documentation", "url": url})
    if online:
        day = int(time() // 86400)
        with ThreadPoolExecutor(max_workers=6) as pool:
            repos = pool.submit(repositories, skill)
            for item, excerpt in zip(sources, pool.map(lambda s: _excerpt(s["url"], skill, day), sources)):
                if excerpt:
                    item["excerpt"] = excerpt
            sources.extend(repos.result())
    return [row for row in sources if row.get("excerpt") or row.get("guide")]
