"""Separate supported personal history from proposed solutions and motivation."""
import re

from .evidence import unsupported_claims
from .resume_links import URL, safe_url
from .task_rules import task_set

PAST = re.compile(r"\bI (?:have|had|built|developed|implemented|worked|work|specialize|led|managed|trained|delivered|designed|improved|reduced|used|created|shipped|achieved|mentored)\b|"
                  r"\bI['’]ve\b|\bmy (?:experience|background|previous|past|last role|achievement|track record)\b|"
                  r"\bmy(?:\s+\w+){1,4}\s+experience\b|\bpast experience\b|"
                  r"\b\d+(?:\.\d+)?\+? years? (?:of |in |with )|^(?:Built|Developed|Implemented|Integrated|Created|Delivered|Designed|Trained|Led|Managed|Improved|Reduced|Achieved|Mentored|Worked|Combined)\b", re.I)


def answer_mode(question: str, *, opening: bool = False) -> str:
    if opening or re.search(r"why.*(?:interested|join|company|role|work here)|what (?:excites|motivates)|motivation", question, re.I):
        return "motivation"
    if re.search(r"your (?:past |previous |professional )?experience|describe.*(?:project|achievement)|tell.*about.*(?:time|experience)", question, re.I):
        return "experience"
    if re.search(r"how (?:would|will|do) you|what (?:approach|steps|strategy)|\bexplain\b|\bdesign\b|\barchitect\b|solve this|technical approach", question, re.I):
        return "approach"
    return "experience"


def grounding_errors(text: str, facts: dict[str, str], fact_ids: list[str], mode: str) -> list[str]:
    if any(key not in facts for key in fact_ids):
        return ["unknown evidence"]
    if re.search("[А-Яа-яЁё]", text) or re.search(r"\b(?:source\.\d+|f\d+)\b|[{}]|fact_ids|```", text):
        return ["invalid answer format"]
    cited = " ".join(facts[key] for key in fact_ids)
    known_urls = {safe_url(match.group(), from_text=True) for match in URL.finditer(cited)}
    errors = []
    if any(safe_url(match.group(), from_text=True) not in known_urls for match in URL.finditer(text)):
        errors.append("unverified resume link")
    parts = re.split(r"(?<=[.!?])\s+|[;,]\s+(?:and\s+)?(?=I (?:would|will|want|aim|plan|intend)\b|My approach\b)|,\s+(?=leveraging (?:my|past)|drawing on (?:my|past))", text, flags=re.I)
    claims = [part for part in parts if PAST.search(part) and not part.endswith("?")]
    if mode == "experience" and not claims and "?" not in text and not re.search(r"clarif|confirm|more details|further information", text, re.I):
        errors.append("no supported experience answer")
    for claim in claims:
        errors.extend(unsupported_claims(claim, facts, fact_ids))
        if not fact_ids:
            errors.append("missing evidence")
        if task_set(claim) - task_set(cited):
            errors.append("unverified past task")
        if re.search(r"\bI (?:built|developed|implemented|delivered|led|managed|designed|improved)\b", claim, re.I) and not any(
                key.startswith("source.") and re.search(r"built|develop|implement|deliver|design|creat|integrat|разработ|созда|внедр|реализ", facts[key], re.I)
                for key in fact_ids):
            errors.append("project claim is not documented")
    return sorted(set(errors))
