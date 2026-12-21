"""Apply explicit CV instructions to the reviewed document, independently of Ollama."""

import re
from dataclasses import dataclass

from . import cv_practice, cv_technology
from .cv_assembly import _covered
from .cv_direct import UNSAFE
from .cv_feedback import mentions
from .cv_focus import measured_result, sentences
from .cv_pdf import Block
from .cv_periods import block_periods, canonical_period
from .cv_review import _tools, interview_issues

_TITLE = re.compile(
    r"(?im)(?:^|(?<=[.;!]))[ \t#>*•–-]*(?:пожалуйста,? |please )?(?:(?:новый|new|измени|замени|поменяй|поставь|сделай|change|set|replace|update)"
    r"\s+)?(?:the )?(?:заголовок|название должности|должность|(?:cv |resume |job )?(?:title|headline))"
    r"(?:\s+(?:резюме|cv))?[ \t]*(?::|[–—=-]|\b(?:на|to|with)\b)[ \t]*(?:\n[ \t]*)?"
    r"([^\n;!?]+?)(?=\.(?:\s|$)|[, ]+(?:и |and )?(?:сделай|выдели|усиль|смести|убери|focus|emphasize|remove)\b|[;!?\n]|$)"
)
_FOCUS = re.compile(
    r"(?i)\b(?:акцент(?:ом)?|фокус|приоритет|выдели|подчеркни|сфокусируйся|сделай упор|усиль|"
    r"раскр(?:ой|ыть)|focus(?: on)?|prioriti[sz]e|emphasi[sz]e|highlight)\b"
)
_RESTORE = re.compile(
    r"(?i)\b(?:верни|восстанов\w*|сохран\w*|не (?:удаляй|теряй)|restore|retain|preserve|keep)"
    r"\b[^.!?\n]{0,60}\b(?:опыт\w*|достижени\w*|кейс\w*|исходник\w*|оригинал\w*|"
    r"achievements?|outcomes?|accomplishments?|experience|original|impact)\b"
)
_DEDUP = re.compile(
    r"(?i)\b(?:дубл(?:и|ь|ей|я)|повтор(?:ы|ов)?|дублировани\w*|deduplicat\w*|duplicates?|repetitions?|redundancies)\b"
)
_SHORTEN = re.compile(
    r"(?i)\b(?:сократи\w*|укороти|ужми|shorten|condense|trim)\s+(?:the )?(?:summary|саммари|профиль|о себе)\b"
)
_LIMIT = re.compile(r"(?i)\b(одного|одн[оу]|двух|два|one|two|[12])\s+(?:предложени\w*|sentences?)\b")
_YEARS = re.compile(r"(?i)\b(\d{1,2})\+?\s*(?:years?|yrs?|лет|год[а]?)\b")


@dataclass(frozen=True)
class Brief:
    title: str
    focus: tuple[str, ...]
    restore: bool
    dedup: bool
    remaining: str
    limit: int = 0

    @property
    def restructure(self) -> bool:
        return bool(self.focus or self.restore or self.dedup)

    @property
    def local(self) -> bool:
        return bool(self.title or self.restructure or self.limit)

    @property
    def needs_model(self) -> bool:
        if not self.remaining:
            return False
        return not re.fullmatch(
            r"(?i)(?:(?:убери|удали|исключи|remove)\s+(?:дубли|повторы|duplicates)|deduplicate)"
            r"(?: в опыте| из резюме)?",
            self.remaining,
        )

    def matches(self, text: str) -> int:
        return sum(mentions(label, text) for label in self.focus)


def parse(instruction: str) -> Brief:
    text = instruction.replace("**", "").replace("\x60", "").strip()
    if re.match(r"(?i)^(?:как|что лучше|стоит ли|почему|why|how|should|what)\b", text) and "?" in text:
        return Brief("", (), False, False, text)
    title = ""
    match = _TITLE.search(text)
    if match:
        value = match[1].strip(" \t*«»\"'“”")
        if (
            2 <= len(value) <= 120
            and value.isprintable()
            and not UNSAFE.search(value)
            and value.split("|")[0].strip()
            and not re.match(
                r"(?i)^(?:не |оставь|како[йе]|улучши|перепиши|сократи|без изменений|unchanged|keep |improve |rewrite )",
                value,
            )
            and not _YEARS.search(value)
            and not re.search(r"[<>{}]|https?:|\d+%", value)
        ):
            title = value
            text = (text[: match.start()] + text[match.end() :]).strip(" \t\n.;,")
    # Extract the requested emphasis, not every tool in a pasted verdict or headline.
    labels: list[str] = []
    # Continuation lines after a comma belong to the same focus list.
    focus_text = re.sub(r",\s*\n\s*", ", ", text)
    for focus in _FOCUS.finditer(focus_text):
        if re.search(r"(?i)\b(?:не|not|don't)\s+(?:делай\s+)?$", focus_text[: focus.start()]):
            continue
        phrase = re.split(r"[\n;!?]|\.\s", focus_text[focus.end() :], 1)[0]
        phrase = re.sub(r"(?i)^[\s:–—-]*(?:на\s+)?", "", phrase).strip(" .")
        for term in re.split(r",|\s+(?:и|and|&)\s+", phrase, flags=re.IGNORECASE):
            term = term.strip()
            tools = _tools(term)
            if tools:
                labels.extend(sorted(tools))
            elif (
                re.fullmatch(r"[a-zA-Z][a-zA-Z0-9+#./-]*(?: [a-zA-Z0-9+#./-]+){0,2}", term)
                or re.fullmatch(r"[а-яё-]+(?: [а-яё-]+)?", term, re.IGNORECASE)
                and term not in {"опыт", "резюме", "результат", "достижения", "опыт работы"}
            ):
                labels.append(term)
    limit = 0
    if match := _SHORTEN.search(text):
        count = _LIMIT.search(text, match.end())
        limit = 1 if count and count[1].lower() not in {"2", "two", "двух", "два"} else 2
    return Brief(
        title,
        tuple(dict.fromkeys(labels))[:24],
        bool(_RESTORE.search(text)),
        bool(_DEDUP.search(text)),
        text,
        limit,
    )


def shorten(text: str, limit: int) -> str:
    parts = sentences(text)
    if not limit or len(parts) <= limit:
        return text
    # Keep the actual tenure even if a user moved it past the opening sentence.
    keep = sorted(range(len(parts)), key=lambda i: not _YEARS.search(parts[i]))[:limit]
    return " ".join(parts[i] for i in sorted(keep))


def supports_expansion(old: str, new: str, group: int, evidence: list[dict]) -> bool:
    """Only a fuller source for this very operation can substantiate additional tools."""
    return any(
        row["group"] == group and _covered(old, row["text"]) and _covered(new, row["text"])
        for row in evidence
    )


def _redundant(text: str, other: str) -> bool:
    # Never collapse distinct metrics, time units or the direction of an outcome.
    if text.casefold() == other.casefold():
        return True
    return _covered(text, other) and not cv_practice.problems(other, source=text)


def organize(blocks: list[Block], brief: Brief, evidence: list[dict], *, restore: int) -> list[Block]:
    """Keep employment boundaries fixed. Recover only verbatim, dated source achievements."""
    periods = block_periods(blocks)
    groups: dict[int, list[int]] = {}
    role = -1
    for i, block in enumerate(blocks):
        if block.kind in {"heading", "subheading"}:
            role = i
        elif block.kind == "bullet" and role in periods:
            groups.setdefault(role, []).append(i)
    replacements: dict[int, list[Block]] = {}
    available = restore
    seen = {b.text.casefold() for b in blocks}
    for role, indices in groups.items():
        lines = [blocks[i].text for i in indices]
        period = canonical_period(periods[role])
        if (
            period
            and available
            and sum(
                blocks[j].text == blocks[role].text and canonical_period(periods[j]) == period for j in groups
            )
            == 1
        ):
            candidates = []
            for fact in evidence:
                text = fact["text"]
                if (
                    fact["employer"].translate(str.maketrans("—–‑", "---")) != blocks[role].text
                    or fact.get("period") != period
                    or text.casefold() in seen
                    or not (brief.matches(text) or (brief.restore and measured_result(text)))
                    or UNSAFE.search(text)
                    or interview_issues(text)
                    or cv_practice.problems(text, source=text)
                    or cv_technology.validate(text, periods[role])
                ):
                    continue
                candidates.append(text)
            for text in sorted(candidates, key=lambda s: (-brief.matches(s), -measured_result(s))):
                if not available or any(_redundant(text, old) for old in lines):
                    continue
                # An abridged version of the same operation need not appear twice.
                lines = [old for old in lines if not _redundant(old, text)]
                lines.append(text)
                seen.add(text.casefold())
                available -= 1
        if brief.dedup:
            kept: list[str] = []
            for line in lines:
                if not any(_redundant(line, old) for old in kept):
                    kept = [old for old in kept if not _redundant(old, line)]
                    kept.append(line)
            lines = kept
        if brief.focus:
            lines.sort(key=lambda s: -brief.matches(s))
        for n, index in enumerate(indices):
            end = n + 1 if n + 1 < len(indices) else len(lines)
            replacements[index] = [Block("bullet", line) for line in lines[n:end]]
    return [row for i, block in enumerate(blocks) for row in replacements.get(i, [block])]


def tenure_note(instruction: str, summary: str) -> str:
    requested = _YEARS.search(instruction)
    shown = _YEARS.search(summary)
    if requested and (not shown or int(requested[1]) > int(shown[1])):
        return f"Стаж {requested[0]} не подтверждён. " + (
            f"В CV сохранено {shown[0]}." if shown else "Стаж не добавлен."
        )
    return ""


def _sections(blocks: list[Block]) -> dict[tuple[str, int], list[str]]:
    """Group by section and role ordinal, so insertions never shift the next employer."""
    result: dict[tuple[str, int], list[str]] = {}
    section = ""
    role = 0
    for b in blocks:
        if b.kind == "role":
            result["Заголовок", 0] = [b.text]
        elif b.kind == "heading":
            section = b.text
        elif b.kind == "subheading":
            role += 1
            section = b.text
        elif section and b.kind in {"text", "bullet"}:
            result.setdefault((section, role), []).append(b.text)
    return result


def differences(previous: list[Block], current: list[Block]) -> list[dict]:
    before, after = _sections(previous), _sections(current)
    changes = []
    for group in dict.fromkeys([*before, *after]):
        old, new = before.get(group, []), after.get(group, [])
        if old == new:
            continue
        while old and new and old[0] == new[0]:
            old, new = old[1:], new[1:]
        while old and new and old[-1] == new[-1]:
            old, new = old[:-1], new[:-1]
        changes.append({"topic": group[0], "before": "\n".join(old), "after": "\n".join(new)})
    if (
        len(changes) == 1
        and changes[0]["topic"] != "Заголовок"
        and changes[0]["before"]
        and changes[0]["after"]
    ):
        changes[0].pop("topic")
    return changes
