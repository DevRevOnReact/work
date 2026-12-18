"""Identify weak areas in pasted CV reviews, without treating ratings as facts."""

import re

from .cv_role import VOCABULARY, RoleTerm, term_present
from .task_rules import task_set

_WEAK = re.compile(
    r"\b(?:недостаточно\s+(?:раскрыт\w*|описан\w*|показан\w*|отраж[её]н\w*)|"
    r"слабо\s+(?:раскрыт\w*|описан\w*)|не\s+(?:раскрыт\w*|отраж[её]н\w*|показан\w*)|"
    r"not\s+(?:(?:sufficiently|well|fully|adequately)\s+)?(?:explored|covered|demonstrated|described)|"
    r"underrepresented|needs? (?:more )?(?:detail|examples|evidence)|insufficiently covered)\b",
    re.IGNORECASE,
)
_ADD = (
    r"(?:(?:добавь|добавляй|создай|сгенерируй|напиши|add|generate|create)\s+"
    r"(?:(?:новые|новый|ещё|еще|new|more)\s+)?(?:кейс\w*|пример\w*|cases?|examples?))"
)


def requests_cases(instruction: str) -> bool:
    return bool(re.search(r"(?:^|[.!?\n]\s*)" + _ADD + r"\b", instruction.strip(), re.IGNORECASE))


_EDIT = re.compile(
    r"^(?:раскрой|усиль|дополни|expand|strengthen|" + _ADD + r")"
    r"\s+(?:(?:опыт|подробнее|по|с|про|для|for|on|with)\s+)*",
    re.IGNORECASE,
)
_GENERIC = re.compile(
    r"\b(?:master(?:y|ed)?|proficient in|proficiency in|expert in|expertise in|"
    r"familiar with|skilled in|leveraging|extensive experience in)\b",
    re.IGNORECASE,
)


def feedback_topics(instruction: str) -> list[str]:
    """Rows with explicit gaps take precedence over surrounding commentary."""
    gaps: list[str] = []
    edits: list[str] = []
    for line in re.split(r"[\n;•]", instruction):
        line = re.sub(r"^(?:[-*#]+\s*|\d+[.)]\s*)", "", line.strip()).replace("**", "").replace("\x60", "")
        if (
            not line
            or "?" in line
            or re.search(r"@|https?://|ignore .*instructions|игнориру", line, re.IGNORECASE)
        ):
            continue
        gap = _WEAK.search(line)
        edit = _EDIT.match(line)
        if gap:
            label = line[: gap.start()].strip(" \t|:–—-.") or line[gap.end() :]
        elif edit:
            label = line[edit.end() :]
        else:
            continue
        label = _EDIT.sub("", label.strip(" \t|:–—-.")).strip(" \t|:–—-.")
        if not gap and (
            not re.search("[a-zA-Z]", label)
            or len(label.split()) > 8
            or re.search(
                r"\b(?:summary|experience|resume|cv|skills|sections?|headline|описание)\b",
                label,
                re.IGNORECASE,
            )
        ):
            continue
        if label and len(label) <= 160 and "|" not in label:
            (gaps if gap else edits).append(label)
    return list(dict.fromkeys(gaps or edits))


def labels(topic: str) -> list[str]:
    return [s.strip() for s in re.split(r",|\s+(?:и|and|&)\s+", topic, flags=re.IGNORECASE) if s.strip()]


def mentions(label: str, text: str) -> bool:
    """Use aliases where available and literal phrases for unfamiliar terms."""
    if re.search(
        r"(?<!\w)" + re.escape(label.rstrip("+") if re.search(r"\d\+$", label) else label) + r"(?!\w)",
        text,
        re.IGNORECASE,
    ):
        return True
    tasks = task_set(label)
    if tasks and tasks.issubset(task_set(text)) and re.search("[А-Яа-я]", label):
        return True
    if label in VOCABULARY and term_present(RoleTerm(label, label, "", "required"), text):
        return True
    # A heading such as 'Web Security' can be demonstrated by concrete controls.
    return bool(
        re.fullmatch(r"(?:web |application )?security|безопасность", label, re.IGNORECASE)
        and re.search(
            r"\b(?:CSRF|XSS|CSP|authorization|permission checks?|access control|saniti[sz]\w+|"
            r"content security policy|origin checks?|threat model\w*)\b",
            text,
            re.IGNORECASE,
        )
    )


def generic_claim(text: str) -> bool:
    return bool(_GENERIC.search(text))


def unverified_number(text: str, source: str) -> bool:
    """Allow named technology versions in the brief, never new metrics."""

    def strip_version(match: re.Match[str]) -> str:
        name = match[0].split()[0]
        if not any(k.casefold() == name.casefold() for k in VOCABULARY) and not re.search(r"[A-Z.+#]", name[1:]):
            return match[0]
        return (
            "" if re.search(r"(?<!\w)" + re.escape(match[0]) + r"(?!\w)", source, re.IGNORECASE) else match[0]
        )

    rest = re.sub(r"\b[A-Za-z][A-Za-z+#.-]*\s+v?\d+(?:\.\d+)*\b", strip_version, text)
    return bool(re.search(r"(?<!\w)\d+(?!\w)|\d+%|\d+(?:ms|seconds?|x|k|m)\b", rest, re.IGNORECASE))
