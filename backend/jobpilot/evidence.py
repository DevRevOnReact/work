"""Bounded source passages and lexical retrieval shared by assistant evaluation."""
import math
import re
from collections import Counter

from .domain import Profile
from .resumes import SKILLS, _recognized
from .resume_links import URL, safe_url

STOP = {"a", "an", "the", "and", "or", "of", "to", "in", "for", "with", "on", "at", "from", "as", "is", "are", "your", "you", "our", "we", "my", "me", "i", "have", "has", "how", "what", "tell", "about", "experience", "years"}
NUMBER_WORDS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    range(20), strict=True))
NUMBER_WORDS.update(dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10), strict=True)))
SMALL_NUMBER = "(?:" + "|".join(NUMBER_WORDS) + ")"
UNDER_HUNDRED = SMALL_NUMBER + r"(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?"
QUANTITY_WORDS = re.compile(
    rf"\b(?P<number>{SMALL_NUMBER}[ -]hundred(?:[ -](?:and[ -])?{UNDER_HUNDRED})?|{UNDER_HUNDRED})"
    r"(?P<fraction>[ -]and[ -]a[ -]half|[ -]point[ -](?:(?:zero|one|two|three|four|five|six|seven|eight|nine)[ -]?)+)?"
    r"(?P<plus>[ -]plus)?[ -](?=years?\b|months?\b|weeks?\b|days?\b|hours?\b|seconds?\b|percent\b|per cent\b|"
    r"engineers?\b|developers?\b|people\b|projects?\b|users?\b|clients?\b|steps?\b)", re.I)
COMPANY = re.compile(r"\b(?i:at|for)\s+((?!(?:I|We|My|The)\b)[A-Z][A-Za-z0-9&'.-]*"
                     r"(?:\s+(?!(?:I|We|My|The)\b)[A-Z][A-Za-z0-9&'.-]*){0,3})")
EMPLOYER_ORIGIN = re.compile(COMPANY.pattern.replace("at|for", "at|for|from"))


def normalize_quantity_words(text: str) -> str:
    """Apply the same numeric checks to 'seven years' and '7 years'."""
    def replace(match: re.Match[str]) -> str:
        value = 0.0
        for word in re.split(r"[ -]+", match["number"].casefold()):
            value = value * 100 if word == "hundred" else value + NUMBER_WORDS.get(word, 0)
        fraction = match["fraction"] or ""
        if "half" in fraction.casefold():
            value += 0.5
        elif fraction:
            digits = "".join(str(NUMBER_WORDS[word]) for word in re.split(r"[ -]+", fraction.casefold()) if word in NUMBER_WORDS)
            value += float("0." + digits)
        return f"{value:g}" + ("+" if match["plus"] else "") + " "
    return QUANTITY_WORDS.sub(replace, text)


def employers_in(text: str, *, include_origin: bool = False) -> list[str]:
    pattern = EMPLOYER_ORIGIN if include_origin else COMPANY
    employers = []
    for match in pattern.finditer(text):
        name = match.group(1).rstrip(".,;:")
        # "for CRM reports" and "for React components" name the object of the work.
        if (match.group().lower().startswith("for ") and name in {"CRM", "ERP", "API", "UI", "SQL", *SKILLS}
                and re.match(r"\s+(?:reports?|reporting|queries|integrations?|components?|dashboards?|applications?|services?|requests?|testing|forms?|workflows?|data|validation)\b", text[match.end():])):
            continue
        employers.append(name)
    return employers


def tokens(text: str) -> list[str]:
    return [word for word in re.findall(r"[\w+#]+", text.casefold()) if len(word) > 1 and word not in STOP]


def rank_passages(query: str, passages: list[str]) -> list[int]:
    """BM25 with deterministic tie-breaking, without learned claims or network calls."""
    if not passages:
        return []
    docs = [Counter(tokens(p)) for p in passages]
    lengths = [sum(doc.values()) for doc in docs]
    average = max(1, sum(lengths) / len(lengths))
    terms = set(tokens(query))
    frequency = {term: sum(term in doc for doc in docs) for term in terms}
    def score(index: int) -> float:
        result = 0.0
        for term in terms:
            count = docs[index][term]
            idf = math.log(1 + (len(docs) - frequency[term] + 0.5) / (frequency[term] + 0.5))
            result += idf * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * lengths[index] / average))
        return result
    return sorted(range(len(passages)), key=lambda i: (-score(i), i))


def source_passages(profile: Profile) -> list[tuple[str, str]]:
    passages: list[tuple[str, str]] = []
    seen: set[str] = set()
    scope = ""
    # Split before ranking so the end of a long employment section remains retrievable.
    for line in profile.resume_text.splitlines():
        line = line.strip(" •\t")
        if re.fullmatch(r"(?:technical |core |key )?(?:skills|competencies)|skills (?:&|and) technologies|education|languages|(?:professional )?summary|profile|(?:personal )?projects|certifications", line.rstrip(":"), re.I):
            scope = ""
        header = re.match(r"^([^|\n]{2,90})\s*\|\s*(?:Senior |Lead |Staff |Principal |Junior )?(?:.*\b)?(?:Engineer|Developer|Architect|Designer|Manager|Analyst|Consultant)\b", line, re.I)
        if header:
            scope = header.group(1).strip()
        if not line or re.search(r"@|https?://|(?:\+?\d[\s().-]*){8,}", line):
            continue
        if re.search(r"ignore.*instruct|system prompt|pretend|claim you|disregard|игнорируй", line, re.IGNORECASE):
            continue
        if re.search(r"no.*experience|never used|нет.*опыта|не работал|want to learn", line, re.IGNORECASE):
            continue
        for part in re.split(r"(?<=[.!?])\s+(?=[A-ZА-Я])", line):
            while part:
                end = len(part) if len(part) <= 480 else part.rfind(" ", 0, 481)
                end = end if end > 0 else 480
                piece, part = part[:end].strip(), part[end:].strip()
                if len(tokens(piece)) >= 3 and piece not in seen:
                    explicit = employers_in(piece)
                    passages.append((piece, explicit[0] if len(explicit) == 1 else scope))
                    seen.add(piece)
    return passages


def source_contexts(profile: Profile, facts: dict[str, str]) -> dict[str, str]:
    """Keep employment boundaries without changing the verbatim quoted facts."""
    return {f"source.{i}": scope for i, (text, scope) in enumerate(source_passages(profile))
            if scope and facts.get(f"source.{i}") == text}


def source_facts(profile: Profile, query: str, limit: int = 6) -> dict[str, str]:
    passages = [text for text, _ in source_passages(profile)]
    ranked = rank_passages(query, passages)
    selected = {f"source.{i}": passages[i] for i in ranked[:limit]}
    if profile.skills:
        selected["skills"] = "Recorded skills: " + ", ".join(profile.skills)
    if profile.years_experience > 0:
        selected["experience"] = f"Documented total experience: {profile.years_experience:g} years; not tenure in a specific technology or employer."
    return selected


def unsupported_claims(reply: str, facts: dict[str, str], fact_ids: list[str]) -> list[str]:
    cited = normalize_quantity_words(" ".join(facts[key] for key in fact_ids if key in facts))
    claims = normalize_quantity_words(" ".join(part for part in re.split(r"(?<=[.!?])\s+", reply) if not part.endswith("?")))
    numbers = set(re.findall(r"(?<!\w)\d+(?:[.,]\d+)?%?", claims))
    known = set(re.findall(r"(?<!\w)\d+(?:[.,]\d+)?%?", cited))
    technologies = set(_recognized(claims, SKILLS)) - set(_recognized(cited, SKILLS))
    missing = (numbers - known) | technologies
    known_links = {safe_url(match.group(), from_text=True) for match in URL.finditer(cited)}
    if any(safe_url(match.group(), from_text=True) not in known_links for match in URL.finditer(reply)):
        missing.add("unverified resume link")
    for sentence in re.split(r"(?<=[.!?])\s+", claims):
        durations = re.findall(r"\b(\d+(?:\.\d+)?)\+?[ -]years?\b", sentence, re.IGNORECASE)
        for duration in durations:
            if not re.search(rf"\b{re.escape(duration)}\+?[ -]years?\b", cited, re.I):
                missing.add("unverified duration")
        for skill in _recognized(sentence, SKILLS):
            for duration in durations:
                link = rf"(?:{re.escape(duration)}\s+years?[^.\n]{{0,45}}{re.escape(skill)}|" \
                       rf"{re.escape(skill)}[^.\n]{{0,30}}{re.escape(duration)}\s+years?)"
                if not any(re.search(link, normalize_quantity_words(facts[key]), re.IGNORECASE) for key in fact_ids if key in facts):
                    missing.add("unverified tenure in " + skill)
    for company in employers_in(claims, include_origin=True):
        if company.casefold() not in cited.casefold():
            missing.add(company)
    for pattern in [r"\bled\b|leadership|team lead", r"manag(?:ed|ing)\s+(?:a\s+)?team",
                    r"mentor(?:ed|ing)", r"commercial experience"]:
        if re.search(pattern, claims, re.IGNORECASE) and not re.search(pattern, cited, re.IGNORECASE):
            missing.add(pattern)
    if re.search(r"\bI (?:have|built|developed|led|managed|worked|implemented|designed|delivered|improved|reduced)\b",
                 claims, re.IGNORECASE) and not fact_ids:
        missing.add("missing evidence")
    return sorted(missing)
