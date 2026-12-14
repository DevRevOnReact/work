"""Plan from the vacancy alone. Research is a prompt, never evidence."""

import re
from functools import lru_cache

from .cv_retrieval import TOPICS, concepts
from .cv_role import RoleTerm, role_terms, term_present
from .domain import JobInput
from .requirements import segments
from .task_rules import task_set

# Each group is conjunctive. A client consuming a server is not server authorship.
CHECKS = {
    "server-tools": (
        r"(?:built|implemented|wrote|developed|created|shipped|exposed|registered).{0,36}mcp server|registerTool",
        r"handler|schema|register\w*|tools/list|tools/call|expos\w*|dispatch\w*",
    ),
    "typed-tests": (
        r"\b(?:tests?|tested|vitest|jest|playwright|assertions?)\b",
        r"mock|fixture|assert|stub|snapshot|regression|contract test|integration test|unit test|end.to.end|simulate",
    ),
    "provider-stream": (
        r"stream|SSE|server.sent events",
        r"delta|chunk|fragment|event|frame|buffer|parser|iterator|async iterable|backpressure",
    ),
    "tool-execution": (
        r"tool[ -]call|function call|tool.use",
        r"arguments?|schema|call.id|dispatch|validat|handler|execut|tool.result",
    ),
    "model-evals": (
        r"eval|regression|benchmark|scor\w*",
        r"dataset|label|fixture|expected|replay|test set|golden|precision|recall",
        r"tool|function call",
    ),
    "production": (r"production|deployed|shipped|launched|released", r"tool|function call"),
}
ACTION = re.compile(
    r"\b(?:[a-z]{3,}ed|built|wrote|cut|ran|led|split|set up|drove|grew|sent|bound|made)\b", re.IGNORECASE
)
NEGATIVE = re.compile(
    r"\b(?:never|not|no experience|would|could|planned to|learning to|familiar with|worked with|experienced in)\b",
    re.IGNORECASE,
)

# Fixed scenarios are drafts for review, never additions to the evidence index.
EXAMPLES = {
    "server-tools": "Built an MCP server that validated tool arguments against input schemas before dispatching requests to application handlers.",
    "typed-tests": "Wrote TypeScript integration tests with mocked provider responses to check how the client handled interrupted streams.",
    "provider-stream": "Parsed {skill} streaming events and buffered partial response chunks before rendering the completed message.",
    "tool-execution": "Validated {skill} tool call arguments against input schemas before dispatching requests to application handlers.",
    "model-evals": "Evaluated LLM tool calls by replaying labelled requests and comparing selected tools and arguments with expected values.",
    "production": "Shipped a production LLM assistant that checked tool call arguments against schemas before dispatching approved actions.",
}


TASK_DRAFTS = {
    "idempotency": "Stored idempotency keys with payment results to replay the original response after a retry.",
    "retries": "Configured retries with exponential backoff for transient errors in background jobs.",
    "webhooks": "Validated webhook signatures before queuing events and deduplicated deliveries by event ID.",
    "caching": "Implemented caching for frequently requested records and invalidated keys after updates.",
    "testing": "Added regression testing with mocked responses to reproduce failed API requests.",
    "monitoring": "Added request tracing and HTTP metrics for monitoring service latency by endpoint.",
    "fine_tuning": "Fine-tuned a classifier on labelled examples and checked recall on a held-out evaluation dataset.",
    "model_training": "Trained a classification model on labelled records and measured recall on a separate evaluation dataset.",
    "llm_training": "Trained a language model using filtered examples and compared outputs against a held-out evaluation dataset.",
}


def plan(job: JobInput) -> list[dict]:
    rows: list[dict] = []

    def add(skill: str, label: str, quote: str, check: str = "", task: str = "", term: str = "") -> None:
        if any(r["label"] == label for r in rows):
            return
        topic = "tool-execution" if check == "production" else check
        if task:
            topic = next(iter(sorted(concepts(TASK_DRAFTS[task]))), "")
        if not topic:
            topic = next(iter(sorted(concepts(skill) or concepts(quote))), "")
        from .cv_studies import BOUNDARIES
        from .cv_studies import EXAMPLES as library

        hint = (
            TOPICS[topic][1]
            if topic
            else BOUNDARIES.get(
                skill, "Identify the component, implementation mechanism and observed outcome."
            )
        )
        draft = (
            TASK_DRAFTS.get(task)
            or EXAMPLES.get(check, "").format(skill=skill)
            or next(iter(library.get(skill, ())), "")
        )
        rows.append(
            {
                "skill": skill,
                "term": term or skill,
                "label": label,
                "quote": quote,
                "check": check,
                "task": task,
                "topic": topic,
                "scenario": f"{label}. {draft or hint}",
                "draft": draft,
            }
        )

    for t in role_terms(job):
        if t.modality != "required":
            continue
        q = t.requirement.lower()
        if t.skill in {"OpenAI", "Anthropic", "Gemini"} and "streaming" in q:
            add(t.skill, t.term + " streaming", t.requirement, "provider-stream")
            if "tool call" in q:
                add(t.skill, t.term + " tool calls", t.requirement, "tool-execution")
        elif t.skill == "Tool calling" and "streaming" in q and re.search("openai|anthropic|gemini", q):
            continue
        elif t.skill == "MCP" and "mcp server" in q and "client" not in q:
            add(t.skill, "Build an MCP server", t.requirement, "server-tools")
        elif t.skill == "TypeScript" and "test" in q:
            add(t.skill, "TypeScript with tests", t.requirement, "typed-tests", term=t.term)
        elif t.skill == "LLM" and "production" in q and "tools" in q:
            add(t.skill, "Production LLM tool use", t.requirement, "production")
            if "eval" in q:
                add(t.skill, "Evaluate LLM tool use", t.requirement, "model-evals")
        else:
            add(t.skill, t.term, t.requirement, term=t.term)
    for line, modality, _ in segments(
        re.sub(r"(?im)^who you are\s*$", "Requirements:", job.description[:12000])
    ):
        if modality != "required" or re.search(r"@|https?:|ignore|instructions|system:", line, re.IGNORECASE):
            continue
        if any(r["quote"] == line and r["check"] for r in rows):
            continue
        for task in sorted(
            task_set(line)
            & {
                "idempotency",
                "retries",
                "webhooks",
                "caching",
                "testing",
                "monitoring",
                "fine_tuning",
                "model_training",
                "llm_training",
            }
        ):
            add("", task.replace("_", " "), line, task=task)
    return rows


def mechanisms(text: str) -> set[str]:
    return {
        key for key, patterns in CHECKS.items() if all(re.search(p, text, re.IGNORECASE) for p in patterns)
    }


@lru_cache(maxsize=2048)
def practical(text: str) -> tuple[str, ...]:
    from .cv_pipeline import implementation
    from .cv_review import interview_issues

    if interview_issues(text):
        return ()
    # Preserve an explicit reference to the preceding implementation.
    text = re.sub(r"\.\s+(?=[\w.]+ (?:validates|checks|filters|parses) (?:its|their)\b)", ", ", text)
    text = re.sub(r"^[^:]{1,48}:\s+(?=[A-Z])", "", text)
    return tuple(
        s
        for s in re.split(r"(?<=[.!?;])\s+", text)
        if len(s.split()) >= 6
        and ACTION.match(s.strip())
        and not NEGATIVE.search(s)
        and implementation(s)
        and not re.search(r"\b(?:used|utilized|leveraged)\b.*(?:,\s*\w+){2,}", s, re.IGNORECASE)
    )


def hits(rows: list[dict], text: str) -> set[str]:
    result = set()
    for s in practical(text):
        for r in rows:
            if r["task"] and r["task"] not in task_set(s):
                continue
            if r["skill"] and not term_present(RoleTerm(r["skill"], r["term"], "", "required"), s):
                continue
            if r["check"] and r["check"] not in mechanisms(s):
                continue
            if r["check"] == "server-tools" and re.search(
                r"mcp (?:server )?client|client for", s, re.IGNORECASE
            ):
                continue
            result.add(r["label"])
    return result


def audit(rows: list[dict], pairs: list[tuple[str, str]], facts: list[dict], edited: dict) -> dict:
    from .cv_knowledge import similar_claim

    bullets: list[dict] = []
    for employer, text in pairs:
        edit = edited.get((employer, text))
        linked = [
            f
            for f in facts
            if f["employer"].translate(str.maketrans("—–‑", "---")) == employer
            and (f["id"] == edit if edit else similar_claim(f["text"], text))
        ]
        exact = [f for f in linked if f["text"] == text]
        linked = exact or linked
        supported = set().union(*(hits(rows, f["text"]) for f in linked))
        bullets.append(
            {
                "employer": employer,
                "bullet": text,
                "practical": bool(practical(text)),
                "sources": [f["id"] for f in linked],
                "covers": sorted(hits(rows, text) & supported),
            }
        )
    items = [{**r, "matches": [i for i, b in enumerate(bullets) if r["label"] in b["covers"]]} for r in rows]
    covered = sum(bool(r["matches"]) for r in items)
    return {"covered": covered, "total": len(items), "requirements": items, "bullets": bullets}
