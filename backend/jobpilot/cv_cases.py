"""Compose short employer-scoped cases before selecting Qwen's writing targets."""

import re
from itertools import combinations

from .cv_focus import sentences
from .cv_review import _mechanisms, _tools, interview_issues
from .cv_role import role_terms, term_present
from .domain import JobInput, Profile

# Each entry matches the role and *both* pieces of evidence. A shared keyword
# or employer alone cannot establish a common product.
LENSES = (
    (
        "load time",
        r"performance|bundle|render|dashboard|latency|web vitals",
        r"CRM dashboards?",
        r"time to interactive|code splitting|lazy loading",
        "Lead with the user's wait or loading cost. Keep transfer size distinct from time to interactive.",
    ),
    (
        "request lifecycle",
        r"react query|network|requests|front.end|dashboard",
        r"CRM dashboards?",
        r"CRM API requests",
        "Describe the interaction and distinguish cache hits, duplicate requests and cancellation.",
    ),
    (
        "asynchronous generation",
        r"\bai\b|llm|generation|async|latency",
        r"LLM APIs?|model providers?",
        r"asynchronous content generation|generation jobs",
        "Explain what happens while a user waits. Separate model calls from client-visible status and failures.",
    ),
    (
        "data access",
        r"sql|flask|reporting|rest|backend|database",
        r"CRM operations|CRM reporting|CRM modules",
        r"queries|permission checks|filtering",
        "Identify which data the API serves and what limits access or repeated database work.",
    ),
    (
        "interaction design",
        r"forms|state management|render|component|design system",
        r"UI library|shared UI|reusable CRM modules",
        r"tables|filtering screens",
        "Describe the screen developers reused and the specific interaction that changed.",
    ),
    (
        "localization",
        r"internationali[sz]|i18n|strapi|next.js|cms|locali[sz]",
        r"Strapi|headless CMS",
        r"internationali[sz]|multilingual",
        "Explain how the site delivers localized content. Separate content delivery from rendering.",
    ),
    (
        "recovery",
        r"reliability|retries|payments|observability|incident",
        r"payment|request tracing|failed generation",
        r"retry|retries|failure states|error handling",
        "Name the failure first. Keep approval, detection and safe retries distinct.",
    ),
)
SPECIFIC = (
    r"CRM dashboards?",
    r"CRM reporting APIs?",
    r"song editor",
    r"support assistant",
    r"sales assistant",
    r"generation jobs",
    r"catalog search",
    r"payment flow",
)


def overlap(a: str, b: str) -> bool:
    if (
        all(re.search(r"\bCRM\b", s) and re.search(r"\bAPIs?\b", s) for s in (a, b))
        and len(_tools(a) & _tools(b)) >= 2
    ):
        return True
    return any(re.search(p, a, re.I) and re.search(p, b, re.I) for p in SPECIFIC)


def _draft(left: str, right: str) -> str:
    # Prefer a pair of independent statements. Never invent a causal connector.
    text = left + " " + right
    if "progress and failure states" in right:
        text = text.replace(", accounting for response latency in the interface.", ".")
        text = re.sub(
            r"Designed typed API contracts and validation rules for asynchronous (.*?)\. The interface shows progress and failure states while requests run\.",
            r"Defined typed API contracts and validation rules for asynchronous \1 so the interface can show progress and report failures.",
            text,
        )
        if "content generation" in left:
            text = text.replace("for asynchronous content generation so", "for asynchronous requests so")
    text = re.sub(r"Built (React and TypeScript) interfaces for ([^.]+)\.", r"Built \2 in \1.", text)
    text = text.replace("and subscription management in React", "and subscription controls in React")
    text = re.sub(
        r"Cut internal CRM dashboard time to interactive from ([0-9.-]+)(?: seconds)? to ([0-9.-]+) seconds through ",
        r"Cut dashboard time to interactive from \1 to \2 seconds through ",
        text,
    )
    # Deduplicate a stack only if it is explicitly present in both API facts.
    match = re.fullmatch(
        r"Built CRM reporting APIs with Python, ([^.]+)\. (Tuned slow queries and cached frequent reads)\.",
        right,
    )
    if match and match[1].replace(", and ", " and ") in left and "REST APIs" in left:
        text = left + " " + match[2] + " in the Python reporting API."
    return text


def _span(lines: list[str], item: dict) -> tuple[int, int] | None:
    start = item["line"] - 1
    assembled = re.sub(r"^[•▪◦*\-]\s+", "", lines[start].strip())
    end = start + 1
    while assembled != item["text"] and item["text"].startswith(assembled) and end < len(lines):
        assembled += " " + lines[end].strip()
        end += 1
    return (start, end) if assembled == item["text"] else None


def compose_cases(p: Profile, job: JobInput, facts: list[dict]) -> tuple[Profile, list[dict]]:
    query = job.title + " " + job.description
    candidates = []
    terms = role_terms(job)
    for a, b in combinations(facts, 2):
        if not a["period"] or (a["employer"], a["period"]) != (b["employer"], b["period"]):
            continue
        if not a["project"] and not b["project"]:
            continue
        if a["project"] and b["project"]:
            if a["project"].casefold() != b["project"].casefold():
                continue
        elif not overlap(a["text"], b["text"]):
            continue
        lenses = list(LENSES)
        if (
            a["project"]
            and b["project"]
            and a.get("origin") in {"owner", "portfolio"}
            and b.get("origin") in {"owner", "portfolio"}
        ):
            # Unseen domains can be composed when both cards independently
            # support distinct requirements for the same named project.
            skills = [{t.skill for t in terms if term_present(t, f["text"])} for f in (a, b)]
            shared_anchor = a.get("confirmed_anchor") and a["confirmed_anchor"] == b.get("confirmed_anchor")
            if skills[0] - skills[1] and skills[1] - skills[0] and (shared_anchor or len(a["project"].split()) >= 2):
                lenses.append(
                    (
                        "project delivery",
                        r".+",
                        r".+",
                        r".+",
                        "Describe two decisions on the same project. Preserve the scope of each effect.",
                    )
                )
        for name, role, first, second, guide in lenses:
            if not re.search(role, query, re.I):
                continue
            for x, y in ((a, b), (b, a)):
                if not re.search(first, x["text"], re.I) or not re.search(second, y["text"], re.I):
                    continue
                # Never combine an approval or a result with a different product.
                if len(_tools(x["text"]) | _tools(y["text"])) > 5:
                    continue
                draft = _draft(x["text"], y["text"])
                if (
                    len(draft.split()) > 46
                    or len(sentences(draft)) != 2
                    or interview_issues(draft)
                    or re.findall(r"\d+(?:\.\d+)?%?", draft)
                    != re.findall(r"\d+(?:\.\d+)?%?", x["text"] + " " + y["text"])
                    or _tools(draft) != _tools(x["text"]) | _tools(y["text"])
                    or _mechanisms(draft) != _mechanisms(x["text"]) | _mechanisms(y["text"])
                ):
                    continue
                score = sum(t.priority for t in terms if term_present(t, draft))
                if name != "project delivery":
                    score += 3 * len(set(re.findall(role, job.description.lower())))
                score += 8 * (x["semantic"] + y["semantic"])
                if score > 3:
                    candidates.append((score, name, guide, x, y, draft))
    lines = p.resume_text.splitlines()
    scores = dict(p.evidence.get("cv_scores", {}))
    used: set[str] = set()
    plans = []
    for _, name, guide, x, y, draft in sorted(candidates, key=lambda row: -row[0]):
        if x["employer"] in used:
            continue
        spans = [_span(lines, item) for item in (x, y)]
        if any(s is None for s in spans):
            continue
        start = min(s[0] for s in spans if s)
        for span in spans:
            if span:
                lines[span[0] : span[1]] = [""] * (span[1] - span[0])
        lines[start] = "• " + draft
        scores[draft] = max(x["semantic"], y["semantic"])
        plans.append(
            {
                "employer": x["employer"],
                "period": x["period"],
                "project": x["project"] or y["project"],
                "angle": name,
                "guide": guide,
                "text": draft,
                "parts": [
                    {"id": f.get("source_id", f["id"]), "text": f["text"], "line": f["line"]} for f in (x, y)
                ],
            }
        )
        used.add(x["employer"])
        if len(plans) == 2:
            break
    if not plans:
        return p, []
    return p.model_copy(
        update={"resume_text": "\n".join(lines), "evidence": {**p.evidence, "cv_scores": scores}}
    ), plans
