"""Structured requirements with verbatim provenance and conservative modality."""
import re
from functools import lru_cache
from typing import Any

from .domain import SKILL_ALIASES, _detected
from .score_rules import EXTRACTION_VERSION
from .task_rules import OWNERSHIP, PRODUCTION, task_set

REQUIRED = r"\bmust\b|\brequired?\b|\brequirements?\b|essential|mandatory|необходим|обязател|требуется"
PREFERRED = r"nice[ -]to[ -]have|preferred|bonus|optional|a plus|not required|желатель|будет плюсом"
HEADINGS = r"requirements|qualifications|what you bring|responsibilities|about us|about the company|benefits|nice[ -]to[ -]have|preferred qualifications|обязанности|требования"
YEAR = r"(?P<years>\d{1,2}(?:[.,]\d+)?)\+?\s*(?:years?|yrs?|лет|года?)"
ATOMS = sorted({a for aa in SKILL_ALIASES.values() for a in aa}, key=len, reverse=True)
ATOM = r"(?<![\w+#])(?:" + "|".join(re.escape(a) for a in ATOMS) + r")(?![\w+#])"
OR_GROUP = re.compile(ATOM + r"(?:\s*(?:,\s*|\s+or\s+)" + ATOM + r")+", re.I)


@lru_cache(maxsize=512)
def segments(text: str) -> list[tuple[str, str, str]]:
    # Preserve the source quotation. A heading changes scope, never the quote itself.
    text = re.sub(r"(?i)(?<!\w)(" + HEADINGS + r")\s*:", r"\n\1:\n", text)
    section = ""
    out = []
    for line in re.split(r"\n|[•◆]|(?<=[.!?;])\s+(?=[A-ZА-Я])", text):
        line = line.strip(" \t-•")
        if not line:
            continue
        heading = re.fullmatch(r"(" + HEADINGS + r")\s*:?", line, re.I)
        if heading:
            section = heading[1].casefold()
            continue
        optional = bool(re.search(PREFERRED, line, re.I) or re.search(PREFERRED, section, re.I))
        company = bool(re.search(r"about us|about the company|benefits", section, re.I))
        modality = "preferred" if optional or company else "required" if (
            re.search(REQUIRED, line, re.I) or section in {"requirements", "qualifications", "what you bring", "требования"}
        ) else "unclear"
        out.append((line, modality, section))
    return out


@lru_cache(maxsize=512)
def extract_requirements(title: str, description: str) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    def add(quote: str, content: str, category: str, modality: str, criterion: str,
            *, alternatives: list[str] | None = None, years: float | None = None,
            scope: str = "", confidence: float = .9, level: str | None = None) -> None:
        output.append({"id": f"r{len(output) + 1}", "normalized": content, "quote": quote,
                       "category": category, "modality": modality, "alternatives": alternatives or [],
                       "combination": "or" if alternatives and len(alternatives) > 1 else "and",
                       "years": years, "scope": scope, "confidence": confidence, "criterion": criterion,
                       "level": level, "extraction_version": EXTRACTION_VERSION})
    for quote, modality, section in segments(description):
        before = len(output)
        company = bool(re.search(r"about us|about the company|benefits", section, re.I) or re.search(
            r"(?:company|business|organization|we)\s+(?:has|have|with|bring|boasts)|founded|in business|компани[яи].*лет", quote, re.I))
        if company:
            continue
        skills = _detected(quote, SKILL_ALIASES)
        # Match local OR lists, leaving surrounding AND requirements independent.
        grouped: set[str] = set()
        for match in OR_GROUP.finditer(quote):
            if re.search(r"\bor\b", match[0], re.I):
                alternatives = sorted(_detected(match[0], SKILL_ALIASES))
                grouped.update(alternatives)
                add(quote, " OR ".join(alternatives), "technology", modality, "stack", alternatives=alternatives)
        for skill in sorted(skills - grouped):
            # Technology duration is represented by its own requirement below.
            criterion = "production" if skill in {"Docker", "Kubernetes", "CI/CD", "Sentry", "Terraform", "Jest", "Playwright", "Git"} else "stack"
            add(quote, skill, "technology", modality, criterion, alternatives=[skill])
        for m in re.finditer(YEAR, quote, re.I):
            start = max(quote.rfind(",", 0, m.start()), quote.rfind(";", 0, m.start())) + 1
            end = re.search(r",|;|\band\s+\d", quote[m.end():], re.I)
            local = quote[start:m.end() + end.start() if end else len(quote)]
            tech = sorted(_detected(local, SKILL_ALIASES))
            is_general = bool(re.search(r"software|engineering|professional|commercial|development|experience|опыт|разработ", local, re.I))
            directional = "machine_learning" if re.search(r"machine learning|\bML\b|model training", local, re.I) else (
                "direction:frontend" if re.search(r"front[ -]?end", local, re.I) else
                "direction:fullstack" if re.search(r"full[ -]?stack", local, re.I) else
                "direction:backend" if re.search(r"back[ -]?end", local, re.I) else "")
            scope = directional or (tech[0] if len(tech) == 1 else "software" if is_general and not tech else "unspecified")
            add(local.strip(), f"{float(m['years'].replace(',', '.')):g} years {scope}", "experience", modality,
                "experience", years=float(m["years"].replace(",", ".")), scope=scope,
                confidence=.95 if scope != "unspecified" else .5)
        for language in ("English", "German", "French", "Spanish", "Russian"):
            if not re.search(r"\b" + language + r"\b", quote, re.I):
                continue
            level = re.search(r"\b[ABC][12]\b", quote, re.I)
            add(quote, language, "language", modality, "communication", level=level[0].upper() if level else None)
        if re.search(r"bachelor|master|phd|degree|диплом|высшее", quote, re.I):
            add(quote, "education", "education", modality, "other")
        if re.search(r"security clearance|certification|travel|on.call|on call|certified", quote, re.I):
            add(quote, "additional obligation", "other", modality, "other")
        if re.search(r"resid|located|based in|work authori|citizen|visa|remote|on.site|onsite|hybrid|office|B2B|contractor|employment", quote, re.I):
            add(quote, "working conditions", "availability", modality, "availability")
        for task in sorted(task_set(quote)):
            owner = "ownership" if task in OWNERSHIP else "production" if task in PRODUCTION else "responsibilities"
            add(quote, task, "task", modality, owner, confidence=.8)
        if len(output) == before and modality == "required" and len(quote.split()) >= 3:
            add(quote, "Additional mandatory condition", "other", modality, "other", confidence=.65)
    for skill in sorted(_detected(title, SKILL_ALIASES)):
        if not any(r["category"] == "technology" and skill in r["alternatives"] for r in output):
            add(title, skill, "technology", "unclear", "stack", alternatives=[skill], confidence=.8)
    return output
