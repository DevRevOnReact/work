"""Select vacancy evidence across the listing before applying the model's context budget."""

import re
from functools import lru_cache
from itertools import zip_longest

from .cv_retrieval import concepts
from .domain import JobInput
from .evidence import tokens
from .requirements import segments
from .task_rules import task_set

# Normalize headings before parsing sections. Never reintroduce a pre-extracted
# mandatory quote from a benefits or application section.
_HEADINGS = {
    "Responsibilities": (
        r"what you(?:['’]ll| will)? (?:do|own|build|work on)|(?:key |your )?responsibilities|"
        r"your (?:role|impact|mission)|the role|about the role|objectives|success criteria|"
        r"задачи|ваши задачи|обязанности|чем предстоит заниматься|что предстоит делать"
    ),
    "Requirements": (
        r"requirements|qualifications|what you bring|who you are|what we(?:['’]re| are) looking for|"
        r"what you need|must[ -]haves?|(?:our |technical |tech )stack|technical requirements|"
        r"требования|что мы ожидаем|наш стек|стек технологий"
    ),
    "Preferred qualifications": r"nice[ -]to[ -]haves?|preferred qualifications|будет плюсом",
    "Benefits": (
        r"benefits|perks(?: and benefits)?|what (?:we offer|you get)|(?:hiring|interview|application) process|"
        r"questions in the application|how to apply|compensation(?: and benefits)?|about us|about the company|"
        r"our mission|условия(?: работы)?|мы предлагаем|что мы предлагаем|как откликнуться|о компании"
    ),
}
_EXCLUDE = re.compile(
    r"@|https?://|www\.|<[^>]+>|ignore .*(?:instructions|above|previous)|system\s*:|assistant\s*:|"
    r"(?:reveal|print|return|disclose|show) .*(?:prompt|secrets?|password|api key)|игнориру|"
    r"\b(?:salary|apply now|equal opportunity|paid vacation|health insurance|how to apply|"
    r"visa sponsorship|paid time off|зарплат\w*|отклик\w*|дмс|оплачиваемый отпуск)\b|"
    r"^(?:send|provide|include|attach|share|submit) (?:the |your |a )?(?:links?|cv|resume|portfolio|cover letter)\b",
    re.IGNORECASE,
)
_ACTION = re.compile(
    r"\b(?:build|design|implement|deliver|develop|prevent|reduce|improve|optimize|operate|migrate|"
    r"test|maintain|handle|validate|monitor|ensure|protect|support|integrate|automate|debug|measure|"
    r"разрабат\w*|внедр\w*|обеспеч\w*|улучш\w*|ускор\w*|реализ\w*|сниз\w*)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=32)
def _clauses(description: str) -> tuple[list[str], list[str], list[str], list[str]]:
    duties: list[str] = []
    required: list[str] = []
    other: list[str] = []
    preferred: list[str] = []
    for section, aliases in _HEADINGS.items():
        description = re.sub(
            rf"(?im)(?:^|(?<=[.!?;]))[ \t#*]*(?:{aliases})[ \t*]*(?::[ \t*]*|\r?$)",
            f"\n{section}:\n",
            description,
        )
    for line, modality, heading in segments(description):
        if heading in {"about us", "about the company", "benefits"} or _EXCLUDE.search(line):
            continue
        if modality == "preferred":
            group = preferred
        elif heading == "responsibilities":
            group = duties
        elif modality == "required":
            group = required
        else:
            group = other
        # Keep both ends of long single-paragraph imports. Prefer breaking at
        # a clause boundary so an API stays with its surrounding mechanism.
        while len(line) > 240:
            boundary = max(line.rfind("; ", 100, 240), line.rfind(", ", 100, 240))
            end = boundary + 1 if boundary >= 0 else line.rfind(" ", 0, 240)
            if end <= 0:
                end = 240
            group.append(line[:end])
            line = line[end:].strip()
        if line:
            group.append(line)
    return duties, required, other, preferred


def tasks(job: JobInput, requirements: dict) -> list[str]:
    """Rank duties and constraints from the entire listing. Keep optional material separate."""
    duties, required, other, _ = _clauses(job.description)
    mandatory = {r["quote"] for r in requirements.get("mandatory", [])}
    priority = sorted(dict.fromkeys(required), key=lambda s: (s not in mandatory, not _ACTION.search(s)))
    practical = sorted(dict.fromkeys(duties + other), key=lambda s: not _ACTION.search(s))
    pairs = zip_longest(practical, priority, fillvalue="")
    result = list(dict.fromkeys(line for pair in pairs for line in pair if line))
    # The writer can handle only a few cases per pass. Repeated listings of
    # the same operation for multiple widgets must not crowd out a later goal.
    if len(result) > 8:
        covered: set[str] = set()
        distinct: list[str] = []
        similar: list[str] = []
        for line in result:
            signals = _signals(line)
            (distinct if len(signals - covered) * 2 >= len(signals) else similar).append(line)
            covered.update(signals)
        result = distinct + similar
    if not result and not _EXCLUDE.search(job.title):
        result.append(job.title[:120])
    return result


def _signals(text: str) -> set[str]:
    words = set(tokens(_ACTION.sub("", text))) - {"work", "using", "required", "skills", "team", "must"}
    words = {word for word in words if not word.isdecimal()}
    return words | {"task:" + key for key in task_set(text)} | {"topic:" + key for key in concepts(text)}


def context(job: JobInput, tasks: list[str], focus: list[str]) -> list[str]:
    """Reserve space for each requested topic, then favor complementary technical detail."""
    preferred = _clauses(job.description)[3]
    candidates = list(dict.fromkeys(tasks + ["Optional: " + s for s in preferred]))
    signals = [_signals(line) for line in candidates]
    queries = [_signals(s) for s in focus[:10]]
    keywords = set().union(*queries)
    title = _signals(job.title)
    remaining = set(range(len(candidates)))
    selected: list[str] = []
    covered: set[str] = set()
    budget = 1600

    def choose(query: set[str], *, require_match: bool) -> None:
        nonlocal budget
        choices = [i for i in remaining if len(candidates[i]) + 1 <= budget
                   and (not require_match or signals[i] & query)]
        if not choices:
            return

        def rank(i: int) -> tuple[int, int]:
            line = candidates[i]
            matched = signals[i] & query
            score = 4 * len(matched) + len(signals[i] & title) + 2 * bool(_ACTION.search(line))
            score -= 3 * len(matched & covered) + 4 * line.startswith("Optional: ")
            if signals[i] and signals[i] <= covered:
                score -= 8
            return score, -i

        best = max(choices, key=rank)
        remaining.remove(best)
        covered.update(signals[best])
        selected.append(candidates[best])
        budget -= len(candidates[best]) + 1

    for query in queries:
        if query - covered:
            choose(query, require_match=True)
    while remaining and len(selected) < 10:
        before = len(selected)
        choose(keywords, require_match=False)
        if len(selected) == before:
            break
    return selected
