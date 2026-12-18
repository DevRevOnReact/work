"""Release-date checks at the precision supplied by a CV's employment dates."""

import calendar
import re
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from .candidate_evidence import MONTHS

if TYPE_CHECKING:
    from .cv_pdf import Block

_MONTHS = {**MONTHS, "sept": 9}
for _number, _names in enumerate(
    (
        "янв январь января",
        "фев февр февраль февраля",
        "мар март марта",
        "апр апрель апреля",
        "май мая",
        "июн июнь июня",
        "июл июль июля",
        "авг август августа",
        "сен сент сентябрь сентября",
        "окт октябрь октября",
        "ноя нояб ноябрь ноября",
        "дек декабрь декабря",
    ),
    1,
):
    _MONTHS.update(dict.fromkeys(_names.split(), _number))

_YEAR = r"(?:19|20)\d{2}"
_MONTH = "(?:" + "|".join(_MONTHS) + r")\.?"
_DATE = (
    rf"(?:\d{{1,2}}\s+)?{_MONTH}\s+{_YEAR}|{_MONTH}\s+\d{{1,2}},?\s+{_YEAR}|"
    rf"\d{{1,2}}[./]\d{{1,2}}[./]{_YEAR}|\d{{1,2}}[./]{_YEAR}|"
    rf"{_YEAR}(?:[-./]\d{{1,2}}(?!\d)(?:[-./]\d{{1,2}}(?!\d))?)?"
)
_NOW = r"present|current|now|today|настоящее время|наст\.? (?:вр\.?|время)|н\.\s*в\.|сейчас"
# Records from cv_knowledge store the two endpoints separated by a space.
_RANGE = re.compile(
    rf"(?<![\w./])({_DATE})(?:\s*(?:г\.?\s*)?(?:[-–—‑−]|\bto\b|\bпо\b)\s*|\s+)"
    rf"({_DATE}|{_NOW})(?![\w/]|\.\d)",
    re.IGNORECASE,
)


def is_period_line(text: str, *, exact: bool = False) -> bool:
    """Resume date line, including a trailing location or duration."""
    if exact:
        return bool(_RANGE.fullmatch(text))
    return bool(_RANGE.match(text) or re.fullmatch(rf"(?:{_DATE})", text, re.IGNORECASE))


def _bounds(token: str) -> tuple[date, date]:
    parts = re.findall(r"\w+", token.casefold())
    if parts[0].isdigit() and len(parts[0]) == 4:
        year, *parts = parts
    else:
        year = parts.pop()
        if len(parts) == 2 and parts[0].isdigit():
            if "/" in token and max(map(int, parts)) <= 12 and parts[0] != parts[1]:
                raise ValueError("Ambiguous day and month")
            if "/" not in token or int(parts[1]) <= 12:
                parts.reverse()
    y = int(year)
    if not parts:
        return date(y, 1, 1), date(y, 12, 31)
    month = int(parts[0]) if parts[0].isdigit() else _MONTHS[parts[0]]
    if len(parts) == 1:
        return date(y, month, 1), date(y, month, calendar.monthrange(y, month)[1])
    day = date(y, month, int(parts[1]))
    return day, day


def canonical_period(heading: str, following: str = "") -> str:
    """Use one precision-preserving format for matching jobs across resumes."""
    periods = _RANGE.findall(heading)
    if is_period_line(following):
        periods.extend(_RANGE.findall(following))
    try:
        ((start, end),) = periods
        parts = []
        for point in (start, end):
            if re.fullmatch(_NOW, point, re.IGNORECASE):
                parts.append("present")
                continue
            minimum, maximum = _bounds(point)
            if minimum == maximum:
                parts.append(minimum.isoformat())
            elif minimum.month == maximum.month:
                parts.append(minimum.strftime("%m/%Y"))
            else:
                parts.append(str(minimum.year))
        return " ".join(parts)
    except (ValueError, KeyError):
        return ""


def available(period: str, released: str) -> bool | None:
    """Could this release have been used by the end of the role?

    None means missing, contradictory or insufficiently precise dates. A year
    alone cannot resolve whether work ended before an October release.
    """
    today = datetime.now(UTC).date()
    try:
        release = date.fromisoformat(released)
        if release > today:
            return False
        ((start, end),) = _RANGE.findall(period)
        first, _ = _bounds(start)
        earliest, latest = (today, today) if re.fullmatch(_NOW, end, re.IGNORECASE) else _bounds(end)
    except (ValueError, KeyError):
        return None
    if first > min(today, latest):
        return None
    if latest < release:
        return False
    return True if max(first, earliest) >= release else None


def block_periods(blocks: list["Block"]) -> dict[int, str]:
    """Use only an Experience heading or its date line, never dates from bullets."""
    periods: dict[int, str] = {}
    experience = False
    index = -1
    for i, block in enumerate(blocks):
        if block.kind == "heading":
            experience = block.text == "Experience"
            index = -1
        elif experience:
            if block.kind == "subheading":
                index = i
            periods.setdefault(index, "")
            if block.kind in {"subheading", "meta"}:
                for match in _RANGE.finditer(block.text):
                    periods[index] = (periods[index] + " " + match[0]).strip()
    return periods
