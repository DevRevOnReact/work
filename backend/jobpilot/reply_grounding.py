"""Separate supported personal history from proposed solutions and motivation."""
import re

from .evidence import employers_in, normalize_quantity_words, unsupported_claims
from .resume_links import URL, safe_url
from .task_rules import task_set

PAST = re.compile(r"\bI (?:have|had|was|built|developed|implemented|worked|work|specialize|led|managed|trained|delivered|designed|improved|reduced|used|created|shipped|achieved|mentored|documented|introduced|integrated|automated|optimized|cut|maintained|supported|spent)\b|"
                  r"\bI['’]ve\b|\bmy (?:experience|expertise|skills|proficiency|background|previous|past|last role|achievement|track record)\b|"
                  r"\bmy(?:\s+\w+){1,4}\s+experience\b|\bpast experience\b|"
                  r"\b(?:this|that|the|my|our) (?:project|role|work|implementation|system|solution)\b[^.!?]{0,65}\b(?:involved|included|reduced|improved|delivered|used|achieved|implemented|integrated|enabled)\b|"
                  r"\b\d+(?:\.\d+)?\+?[ -]years? (?:of |in |with )|^(?:Built|Developed|Implemented|Integrated|Created|Delivered|Designed|Trained|Led|Managed|Improved|Reduced|Achieved|Mentored|Worked|Combined|Documented|Introduced|Automated|Optimized|Cut|Maintained|Supported)\b", re.I)
HISTORY_DETAILS = {
    "access control": re.compile(r"\brbac\b|role[ -]based (?:access|control)|access control", re.I),
    "accessibility": re.compile(r"\bwcag\b|accessib(?:le|ilit\w*)|\ba11y\b", re.I),
}
PROPOSAL = re.compile(r"\b(?:I|we) (?:would|will|want|aim|plan|intend|propose)\b|\b(?:would|will|could|should)\b|\bproposed (?:approach|plan|solution)\b", re.I)
CLARIFICATION = re.compile(r"clarif|confirm|more details|further information", re.I)


def history_tasks(text: str) -> set[str]:
    return task_set(text) | {key for key, pattern in HISTORY_DETAILS.items() if pattern.search(text)}


def answer_mode(question: str, *, opening: bool = False) -> str:
    if opening or re.search(r"why.*(?:interested|join|company|role|work here)|what (?:excites|motivates)|motivation", question, re.I):
        return "motivation"
    if re.search(r"your (?:past |previous |professional )?experience|describe.*(?:project|achievement)|tell.*about.*(?:time|experience)", question, re.I):
        return "experience"
    if re.search(r"how (?:would|will|do) you|what (?:approach|steps|strategy)|\bexplain\b|\bdesign\b|\barchitect\b|solve this|technical approach", question, re.I):
        return "approach"
    return "experience"


def grounding_errors(text: str, facts: dict[str, str], fact_ids: list[str], mode: str,
                     fact_contexts: dict[str, str] | None = None, question: str = "") -> list[str]:
    if any(key not in facts for key in fact_ids):
        return ["unknown evidence"]
    if re.search("[А-Яа-яЁё]", text) or re.search(r"\b(?:source\.\d+|f\d+)\b|[{}]|fact_ids|```", text):
        return ["invalid answer format"]
    contexts = dict(fact_contexts or {})
    for key in fact_ids:
        explicit = employers_in(facts[key])
        if len(explicit) == 1:
            contexts.setdefault(key, explicit[0])
    # Context is server-owned provenance, not model-supplied evidence.
    scoped_facts = {key: f"At {contexts[key]}: {value}" if contexts.get(key) else value for key, value in facts.items()}
    cited = " ".join(scoped_facts[key] for key in fact_ids)
    known_urls = {safe_url(match.group(), from_text=True) for match in URL.finditer(cited)}
    errors = []
    if re.search(r"\b(?:describe|discuss|tell.*about|give.*example).*\bproject\b", question, re.I):
        project_employers = {contexts[key].casefold() for key in fact_ids if key.startswith("source.") and contexts.get(key)}
        if len(project_employers) > 1:
            errors.append("multiple employment contexts for one project")
    if any(safe_url(match.group(), from_text=True) not in known_urls for match in URL.finditer(text)):
        errors.append("unverified resume link")
    parts = re.split(r"(?<=[.!?])\s+|[;,]\s+(?:and\s+)?(?=I (?:would|will|want|aim|plan|intend)\b|My approach\b)|\s+(?=(?:by\s+)?(?:leveraging (?:my|past)|drawing on (?:my|past)))", text, flags=re.I)
    claims = [part for part in parts if not part.endswith("?") and (
        PAST.search(normalize_quantity_words(part)) or
        (mode == "experience" and not PROPOSAL.search(part) and not CLARIFICATION.search(part)))]
    if mode == "experience" and not claims and "?" not in text and not CLARIFICATION.search(text):
        errors.append("no supported experience answer")
    active_employer = ""
    for claim in claims:
        errors.extend(unsupported_claims(claim, scoped_facts, fact_ids))
        if not fact_ids:
            errors.append("missing evidence")
        if history_tasks(claim) - history_tasks(cited):
            errors.append("unverified past task")
        employers = employers_in(claim, include_origin=True)
        employers.extend(scope for scope in set(contexts.values()) if re.search(rf"\b(?:at|for|from|with)\s+{re.escape(scope)}\b", claim, re.I))
        if employers:
            active_employer = employers[0].casefold()
        elif re.match(r"Separately\b|Elsewhere\b|Across (?:my )?(?:roles|projects)\b", claim, re.I):
            active_employer = ""
        if active_employer:
            scoped_ids = [key for key in fact_ids if contexts.get(key, "").casefold() == active_employer]
            scoped_text = " ".join(scoped_facts[key] for key in scoped_ids)
            if (not scoped_ids or unsupported_claims(claim, scoped_facts, scoped_ids)
                    or history_tasks(claim) - history_tasks(scoped_text)):
                errors.append("unverified employer/project association")
        if re.search(r"\bI (?:built|developed|implemented|delivered|led|managed|designed|improved)\b", claim, re.I) and not any(
                key.startswith("source.") and re.search(r"built|develop|implement|deliver|design|creat|integrat|разработ|созда|внедр|реализ", facts[key], re.I)
                for key in fact_ids):
            errors.append("project claim is not documented")
    return sorted(set(errors))


def proposed_answer(text: str) -> str:
    """Keep complete future-facing sentences, without candidate-history assertions."""
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        if (PROPOSAL.search(sentence) and not PAST.search(normalize_quantity_words(sentence))
                and not re.search(r"\bmy\b|\bhaving\b|\bprevious(?:ly)?\b|\bformerly\b|\bpast experience\b", sentence, re.I)
                and not grounding_errors(sentence, {}, [], "approach")):
            kept.append(sentence)
    return " ".join(kept)
