"""Derive the short sections from the work that actually fits in the reviewed PDF."""

import re
from dataclasses import replace

from . import cv_technology as technology
from .cv_feedback import mentions
from .cv_focus import VacancyFocus, measured_result, sentences
from .cv_pdf import Block
from .cv_periods import block_periods
from .cv_practice import problems
from .cv_review import _mechanisms, _tools, interview_issues
from .cv_role import role_terms, term_present
from .cv_skills import CATEGORY, DISPLAY
from .domain import JobInput, Profile


def experience(blocks: list[Block]) -> list[str]:
    periods = block_periods(blocks)
    role = -1
    active = False
    lines = []
    for i, block in enumerate(blocks):
        if block.kind == "heading":
            active = block.text == "Experience"
        elif active and block.kind == "subheading":
            role = i
        elif (
            active
            and block.kind == "bullet"
            and not interview_issues(block.text)
            and not problems(block.text, source=block.text)
            and not technology.validate(block.text, periods.get(role, ""))
        ):
            lines.append(block.text)
    return lines


def skills(lines: list[str], job: JobInput, focus: tuple[str, ...] = (), *, confirmed: tuple[str, ...] = ()) -> list[str]:
    """Never upgrade a used tool to the version or variant requested by the listing."""
    requested = role_terms(job)
    priority = dict.fromkeys([*focus, *confirmed, *(term.skill for term in requested)])
    names: dict[str, str] = {}
    versions: dict[str, list[str]] = {}
    features: dict[str, list[str]] = {}
    categories = CATEGORY.copy()
    for line in lines:
        tools = _tools(line)
        # Also support product names outside the built-in vocabulary, verbatim.
        for label in focus:
            if label not in CATEGORY and re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", line, re.IGNORECASE):
                tools.add(label)
        for term in requested:
            if term_present(replace(term, term=term.skill), line) and (
                term.skill not in CATEGORY or term.skill in tools
            ):
                tools.add(term.skill)
        for ref in technology.references(line):
            if ref.feature:
                label = ref.feature
                if label == "React Server Components" and re.search(r"\bRSCs?\b", line):
                    label = "RSC"
                if label.casefold() not in line.casefold():
                    continue
                # Group APIs only with tools actually named in the same case.
                parent = ref.tech if ref.tech in tools else ""
                categories[label] = CATEGORY.get(ref.tech, "Tools")
                features.setdefault(parent, []).append(label)
            else:
                tools.add(ref.tech)
                versions.setdefault(ref.tech, []).append(ref.version)
        for tool in sorted(tools):
            names.setdefault(tool, DISPLAY.get(tool, tool))
    for name in confirmed:
        names.setdefault(name, DISPLAY.get(name, name))
    for tool, values in versions.items():
        names[tool] = tool + " " + ", ".join(dict.fromkeys(values))
    for tool, capabilities in features.items():
        labels = list(dict.fromkeys(capabilities))
        if tool:
            names[tool] += " (" + ", ".join(labels[:3]) + ")"
        else:
            for label in labels:
                names.setdefault(label, label)
    for short, long in (("CSS", "CSS-in-JS"), ("HTML", "Semantic HTML"), ("LLM", "LLM API")):
        if long in names and short not in priority:
            names.pop(short, None)
    groups: dict[str, list[str]] = {}
    primary = [tool for tool in priority if tool in names]
    secondary = [tool for tool in names if tool not in priority]
    for tool in (primary + secondary[:max(0, 12 - len(primary))])[:16]:
        groups.setdefault(categories.get(tool, "Tools"), []).append(names[tool])
    return [f"{category} | {', '.join(labels)}" for category, labels in groups.items()]


# Compress only operations explicitly named in a single achievement. Never
# connect a tool in one bullet to a result or a product from another bullet.
_SUBJECTS = (
    (r"\b(?:partial pre-?rendering|PPR)\b[^.]*\bNext\.?js\b", "partial prerendering with Next.js"),
    (r"\b(?:partial pre-?rendering|PPR)\b", "partial prerendering"),
    (
        r"\bforms?\b.*\bServer Actions?\b|\bServer Actions?\b.*\bforms?\b",
        "form submissions through Server Actions",
    ),
    (r"\bServer Actions?\b", "server-side mutations"),
    (r"\b(?:RSCs?|server components?)\b", "server-rendered components"),
    (
        r"\bidempoten\w*.*\b(?:payments?|charges?)\b|\b(?:payments?|charges?)\b.*idempoten",
        "idempotent payments",
    ),
    (r"\bidempotency keys?\b", "idempotency keys"),
    (r"\b(?:code[- ]splitting|split\w* (?:the )?(?:bundle|code))\b", "code splitting"),
    (r"\b(?:cached|caching|cache-aside)\b[^.]*\bRedis\b", "caching in Redis"),
    (r"\b(?:React Query|TanStack Query)\b[^.]*\bcach\w*", "query caching with TanStack Query"),
    (r"\b(?:cached|caching|cache-aside)\b", "caching"),
    (r"\b(?:request deduplication|deduplicat\w* (?:API |HTTP )?requests)\b", "request deduplication"),
    (r"\b(?:request cancellation|cancel\w* (?:stale |pending )?requests)\b", "request cancellation"),
    (r"\b(?:role-based access|permission checks?)\b", "access control"),
    (r"\b(?:CSRF|cross-site request forgery)\b", "CSRF protection"),
    (r"\bDocker\b.*\bmulti-stage builds?\b|\bmulti-stage Docker images?\b", "multi-stage Docker builds"),
    (r"\bPython APIs?\b", "Python API development"),
    (r"\b(?:multi-stage builds?)\b", "multi-stage builds"),
    (r"\b(?:tool calls?|function calling)\b", "tool calling"),
    (r"\b(?:vector search|similarity search)\b", "vector search"),
    (r"\b(?:schema validation|validat\w* [^.]*against a schema)\b", "schema validation"),
    (r"\b(?:query plans?|query tuning)\b", "query analysis"),
    (r"\b(?:integration tests?)\b", "integration testing"),
    (r"\b(?:asyncio\.TaskGroup|concurrent coroutines?)\b", "concurrent tasks"),
)
_PRODUCT = re.compile(
    r"\b(?:checkout (?:forms?|flows?|dashboards?)|CRM dashboards?|payment (?:APIs?|services?)|"
    r"reporting (?:APIs?|dashboards?)|data imports?|background jobs?|content generation|"
    r"search results?|design systems?|order processing|API requests?|web forms?)\b",
    re.IGNORECASE,
)


def overview(profile: Profile, job: JobInput, lines: list[str], emphasis: tuple[str, ...] = ()) -> str:
    from .cv_editor import summary

    opening = summary(profile, job, [], [])
    if not consistent_summary(opening, lines):
        from .cv_editor import target_role

        title = target_role(job, profile)
        role = re.search(
            r"(?i)\b(?:front[ -]?end |back[ -]?end |full[ -]?stack |software )?"
            r"(?:engineer|developer|architect|scientist|analyst|designer|manager)\b",
            title,
        )
        opening = (role[0] if role else "Software Engineer") + opening[len(title) :]
    focus = VacancyFocus(job)
    topics: list[str] = []
    def score(text: str) -> tuple[int, float]:
        return sum(mentions(label, text) for label in emphasis), focus.score(text) + 4 * measured_result(text)

    for line in sorted(lines, key=score, reverse=True):
        subject = next(
            (
                label
                for part in sentences(line)
                for pattern, label in _SUBJECTS
                if re.search(pattern, part, re.IGNORECASE)
            ),
            "",
        )
        if not subject:
            product = _PRODUCT.search(line)
            if product:
                subject = product[0]
                if not subject.endswith(("s", "ing", "tion")):
                    subject = "a " + subject
            else:
                first = sentences(line)[0].rstrip(".")
                # Preserve an unfamiliar operation in the applicant's own terms.
                verbs = {
                    "built": "building",
                    "configured": "configuring",
                    "implemented": "implementing",
                    "migrated": "migrating",
                    "designed": "designing",
                    "developed": "developing",
                    "automated": "automating",
                    "deployed": "deploying",
                    "integrated": "integrating",
                    "validated": "validating",
                    "tested": "testing",
                    "protected": "protecting",
                    "optimized": "optimizing",
                    "created": "creating",
                    "rendered": "rendering",
                }
                verb, _, detail = first.partition(" ")
                if (
                    verb.lower() in verbs
                    and 4 <= len(detail.split()) <= 14
                    and not re.search(r"\d+%", detail)
                ):
                    subject = verbs[verb.lower()] + " " + detail
        if subject and subject.casefold() not in {t.casefold() for t in topics}:
            topics.append(subject)
        if len(topics) == 2:
            break
    if not topics:
        return opening
    return opening + " My work includes " + " and ".join(topics) + "."


def consistent_summary(text: str, lines: list[str]) -> bool:
    """A manually edited overview cannot join mechanisms and tools across projects."""
    for clause in re.split(r"(?<=[.!?])\s+|;\s+", text):
        tools = _tools(clause)
        refs = set(technology.references(clause))
        mechanisms = _mechanisms(clause)
        if (tools or refs or mechanisms) and not any(
            tools <= _tools(line)
            and refs <= set(technology.references(line))
            and mechanisms <= _mechanisms(line)
            for line in lines
        ):
            return False
    return True


def align(blocks: list[Block], profile: Profile, job: JobInput, *, focus: tuple[str, ...] = ()) -> list[Block]:
    """Update derived sections without re-editing or moving the selected achievements."""
    lines = experience(blocks)
    rows = skills(lines, job, focus, confirmed=tuple(profile.evidence.get("cv_stack", [])))
    result: list[Block] = []
    section = ""
    for block in blocks:
        if block.kind == "heading":
            if section == "Experience" and rows:
                result.extend([Block("heading", "Technical Skills"), *(Block("text", row) for row in rows)])
            section = block.text
            if section == "Summary":
                result.extend([block, Block("text", overview(profile, job, lines, focus))])
            elif section != "Technical Skills":
                result.append(block)
        elif section not in {"Summary", "Technical Skills"}:
            result.append(block)
    if section == "Experience" and rows:
        result.extend([Block("heading", "Technical Skills"), *(Block("text", row) for row in rows)])
    return result
