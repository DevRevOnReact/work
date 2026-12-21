"""Presentation rules for vacancy-specific CVs only."""
import re

_NATIVE = re.compile(r"\b(?:native(?: speaker)?|mother tongue|родн(?:ой|ая|ым))\b", re.I)
_TELEGRAM = re.compile(
    r"(?:\b(?:telegram|телеграм|tg)\b\s*[:=-]?\s*)?"
    r"(?:(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/[^\s|,;]+"
    r"|tg://[^\s|,;]+|(?<![\w.+-])@[\w_]+)", re.I)
_REGION = re.compile(
    r"\b(?:(?:remote|based in|available in|open to|only)\s+)?EMEA(?:\s+(?:only|remote|region))?\b"
    r"|\b(?:(?:long[- ]term|open to|available for|only)\s+)?B2B"
    r"(?:\s+(?:contracts?|contractor|engagements?|only|basis))*\b", re.I)


def header_line(line: str) -> str:
    pieces = []
    for part in re.split(r"\s*[|;•·]\s*", line):
        part = part.strip()
        if _NATIVE.search(part) and not re.search(r"\b(?:React|Cloud)[ -]Native\b|@|://", part, re.I):
            continue
        part = _TELEGRAM.sub("", part)
        part = re.sub(r"\b(?:telegram|телеграм|tg)\b\s*:?\s*\w*$", "", part, flags=re.I)
        if not re.search(r"@|://", part):
            part = _REGION.sub("", part)
        part = re.sub(r"\(\s*\)", "", part).strip(" ,:–—-")
        if part and part.casefold() not in {"only", "remote only", "long-term", "contracts"}:
            pieces.append(part)
    return " | ".join(dict.fromkeys(pieces))


def languages(lines: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for line in lines:
        for entry in re.split(r"\s*[|,;•·]\s*", line):
            entry = entry.strip(" -•")
            if not entry or _NATIVE.search(entry) or entry.casefold() in seen:
                continue
            result.append(entry)
            seen.add(entry.casefold())
    return [" | ".join(result)] if result else []
