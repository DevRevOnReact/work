"""Grounded, employer-scoped CV writing with a separate evidence set per resume."""
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, Field

from .assistant_model import model_options
from .config import settings
from .cv_periods import canonical_period, is_period_line
from . import cv_technology as tech
from .cv_focus import VacancyFocus
from .cv_retrieval import concepts
from .cv_role import POLICY_VERSION, VOCABULARY, declared_skills, relevant_tools
from .cv_review import review_rewrite, trim_model_filler
from .cv_review import technical_error as technical_error  # Public import used by earlier editorial evaluations.
from .domain import JobInput, Profile, _detected
from .evidence import tokens

LIBRARY = json.loads(Path(__file__).with_name("cv_research.json").read_text(encoding="utf-8"))
VERSION = "cv-experience-v6-editor-" + POLICY_VERSION + hashlib.sha256(json.dumps(LIBRARY,sort_keys=True).encode()).hexdigest()[:12]
_HEADINGS = {"experience", "work experience", "professional experience", "employment", "employment history", "career history", "опыт работы", "опыт"}
_END = {"summary", "skills", "technical skills", "education", "languages", "projects", "selected projects", "personal projects", "профиль", "навыки", "образование", "проекты", "profile", "professional summary", "about me", "о себе", "technical expertise", "technologies", "технические навыки", "языки"}
_BULLET = re.compile(r"^\s*[•▪◦*\-]\s+")


@dataclass(frozen=True)
class ExperienceFact:
    id: str
    employer: str
    text: str
    line: int


class ExperienceEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source_id: str = Field(min_length=16, max_length=64)
    employer: str = Field(min_length=1, max_length=250)
    text: str = Field(min_length=15, max_length=600)


class ExperienceBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: list[ExperienceEdit] = Field(min_length=1, max_length=4)


def experience_facts(profile: Profile) -> list[ExperienceFact]:
    lines = profile.resume_text.splitlines()
    facts: list[ExperienceFact] = []
    active = False
    employer = ""
    text = ""
    start = 0
    in_bullet = False
    def finish() -> None:
        nonlocal text, in_bullet
        if text and employer:
            key = hashlib.sha256((str(profile.active_resume_id) + "\0" + profile.resume_text + "\0" + str(start)).encode()).hexdigest()[:24]
            facts.append(ExperienceFact(key, employer, text, start + 1))
        text = ""
        in_bullet = False
    for index, raw in enumerate(lines):
        value = raw.strip();label = value.rstrip(":").casefold()
        if label in _HEADINGS:
            finish();active = True;continue
        if label in _END:
            finish();active = False;continue
        if not active or not value:
            continue
        following = lines[index+1].strip() if index+1 < len(lines) else ""
        header = not _BULLET.match(value) and ("|" in value and re.search(r"engineer|developer|architect|manager", value, re.I)
                   or is_period_line(following) or re.search(r"\b(?:19|20)\d{2}\s*[-–—]", value))
        if header and not is_period_line(value):
            finish();employer = value;continue
        if is_period_line(value):
            finish();continue
        if _BULLET.match(value):
            finish();text = _BULLET.sub("", value);start = index;in_bullet = True
        elif text and (in_bullet or not re.search(r"[.!?:;]$", text) or value[0].islower()):
            text += " " + value
        elif employer and not re.search(r"https?://|@", value):
            finish();text = value;start = index
    finish()
    return facts


def direction_for(profile: Profile) -> str:
    from .matching_v3 import infer_direction
    value = infer_direction(profile)
    return value if value in LIBRARY["directions"] else "fullstack"


def task_focus(text: str, vacancy: JobInput) -> list[str]:
    """Only pass curated questions shared by this task and the target role."""
    role = vacancy.title + " " + vacancy.description
    return [question for target, evidence, question in LIBRARY["task_guides"]
            if re.search(target, role, re.I) and re.search(evidence, text, re.I)][:2]


def selected_facts(profile: Profile, vacancy: JobInput) -> list[ExperienceFact]:
    focus = VacancyFocus(vacancy)
    # Only rewrite bullets retained by the PDF selection. A second sentence outside
    # that selection would otherwise invalidate the entire reviewed download.
    groups: dict[str, list[ExperienceFact]] = {}
    for item in experience_facts(profile):
        groups.setdefault(item.employer, []).append(item)
    facts: list[ExperienceFact] = []
    for i, group in enumerate(groups.values()):
        indices = focus.select_experience([item.text for item in group], 4 if i == 0 else 2,
                                          2000 if i == 0 else 1200, profile.evidence.get("cv_scores"))
        facts.extend(group[j] for j in indices)
    ranked = sorted(enumerate(facts), key=lambda pair: (
        -focus.score(pair[1].text) - 3 * bool(task_focus(pair[1].text, vacancy)), pair[0]))
    selected: list[ExperienceFact] = []
    if profile.evidence.get("cv_pipeline"):
        # Spend generation slots on distinct requirements and additional sources.
        covered: set[str] = set()
        satisfied: set[str] = set()
        obligations = profile.evidence.get("cv_mandatory", {})
        retrieved = set(profile.evidence["cv_retrieved"])
        while ranked and len(selected) < 4:
            def priority(pair: tuple[int, ExperienceFact]) -> float:
                i, f = pair
                tools = {r["requirement"] for r in profile.evidence["cv_mapping"] if f.id in r["sources"]}
                return (1000 * len(set(obligations.get(f.id, [])) - satisfied) + 8 * len(tools - covered) + 5 * (f.id in retrieved)
                        + 18 * (f.id in profile.evidence.get("cv_cases",{}))
                        + focus.score(f.text) + 10 * profile.evidence.get("cv_scores",{}).get(f.text,0.) - i * .001)
            pair = max(ranked, key=priority)
            ranked.remove(pair)
            f = pair[1]
            if len(f.text.split()) > 55 or (selected and priority(pair) <= 0):
                continue
            selected.append(f)
            satisfied.update(obligations.get(f.id, []))
            covered.update(r["requirement"] for r in profile.evidence["cv_mapping"] if f.id in r["sources"])
        return selected
    for _, fact in ranked:
        if fact.employer not in {f.employer for f in selected} and focus.score(fact.text) > 0:
            selected.append(fact)
        if len(selected) == 2:
            break
    if not selected and facts:
        selected = [facts[0]]
    if len(selected) == 1:
        other = next((fact for _, fact in ranked if fact.id != selected[0].id and fact.employer == selected[0].employer), None)
        if other:
            selected.append(other)
    return selected


def _numbers(text: str) -> list[tuple[str, str]]:
    units = {"second":"s", "seconds":"s", "millisecond":"ms", "milliseconds":"ms",
             "minute":"min", "minutes":"min", "hours":"h", "hour":"h", "percent":"%"}
    return [(number, units.get(unit.lower(), unit.lower())) for number, unit in re.findall(
        r"(\d+(?:[.,]\d+)?)\s*(%|[A-Za-z]+)?", text)]


def copied_from_vacancy(text: str, vacancy: JobInput) -> bool:
    words = re.findall(r"[\w#+]+", text.casefold())
    if len(words) < 10:
        return False
    brief = " " + " ".join(re.findall(r"[\w#+]+", vacancy.description.casefold())) + " "
    return any(" " + " ".join(words[i:i+10]) + " " in brief for i in range(len(words)-9))


def validate_edits(edits: list[ExperienceEdit], profile: Profile, vacancy: JobInput, *, declared: set[str] | None = None) -> None:
    facts = {fact.id: fact for fact in experience_facts(profile)}
    seen = set()
    for edit in edits:
        fact = facts.get(edit.source_id)
        if not fact or fact.employer != edit.employer or edit.source_id in seen:
            raise ValueError("Experience attribution does not match the selected source resume")
        seen.add(edit.source_id)
        if edit.text != fact.text and tech.references(edit.text):
            before = profile.resume_text.splitlines()[:fact.line - 1]
            index = next((i for i in reversed(range(len(before))) if before[i].strip() == fact.employer), None)
            period = canonical_period(fact.employer, before[index + 1] if index is not None and index + 1 < len(before) else "")
            issues = tech.validate(edit.text, period)
            if issues:
                raise ValueError(issues[0])
        if profile.evidence.get("cv_mandatory",{}).get(fact.id):
            from . import cv_mandatory as mandatory
            if set(profile.evidence["cv_mandatory"][fact.id]) - mandatory.hits(mandatory.plan(vacancy),edit.text):
                raise ValueError("Preserve the mandatory implementation and its mechanism")
        if re.search(r"[А-Яа-яЁё]|\b(?:would|could|might|maybe|possibly|potentially)\b|\bI\b|\bwe\b", edit.text, re.I):
            raise ValueError("Experience must be a concise English achievement, not a proposed plan")
        if edit.text != fact.text and copied_from_vacancy(edit.text, vacancy):
            raise ValueError("Describe the original work in your own words without copying vacancy sentences")
        if re.search(r"\b(?:you will|the candidate|must have|required to|responsibilities include)\b", edit.text, re.I):
            raise ValueError("Remove job instructions and describe the implementation")
        if _numbers(edit.text) != _numbers(fact.text):
            raise ValueError("Experience metrics must retain their exact source values and order")
        if edit.text != fact.text:
            from .cv_practice import problems
            errors = problems(edit.text, source=fact.text)
            if errors:
                raise ValueError(errors[0])
        if fact.id in profile.evidence.get("cv_cases",{}):
            from .cv_focus import sentences
            from .cv_review import _mechanisms, _tools
            source_parts, edited_parts = sentences(fact.text), sentences(edit.text)
            if len(edited_parts)!=2:
                raise ValueError("Use two sentences. Keep each source operation separate.")
            for original,revision in zip(source_parts,edited_parts,strict=True):
                if (_numbers(original)!=_numbers(revision) or _tools(original)!=_tools(revision)
                        or _mechanisms(original)!=_mechanisms(revision)):
                    raise ValueError("Keep every tool, mechanism and metric in its original sentence")
                if re.match(r"^(?:This|That|As a result|Consequently|Therefore|In turn)\b",revision,re.I):
                    raise ValueError("Describe the second operation directly without implying new causality")
                if len(set(tokens(original)) & set(tokens(revision))) < .45 * len(set(tokens(original))):
                    raise ValueError("Retain each operation and product from the corresponding source sentence")
        for claim in ("secure","fault-tolerant","scalable","real-time","zero downtime","high availability","production-grade"):
            if claim in edit.text.lower() and claim not in fact.text.lower():
                raise ValueError("Remove the unsupported qualifier " + claim)
        review_rewrite(fact.text, edit.text)
        allowed = _detected(fact.text, VOCABULARY)
        if allowed & {"PostgreSQL", "MySQL", "SQLite"}: allowed.add("SQL")
        if allowed & {"React", "TypeScript", "Next.js", "Vue", "Node.js"}: allowed.add("JavaScript")
        if declared is None and _detected(edit.text, VOCABULARY) - allowed:
            raise ValueError("A technology cannot move from another employer or resume into this achievement")
        source_terms = {name.rstrip(".") for name in re.findall(r"[\w.]+",fact.text.casefold())}
        for skill in _detected(edit.text, VOCABULARY) & allowed:
            source_terms.update(re.findall(r"[\w.]+",skill.casefold()))
            for alias in VOCABULARY[skill]:
                source_terms.update(re.findall(r"[\w.]+",alias.casefold()))
        new_names = {term for term in re.findall(r"\b[A-Z][A-Za-z.]*\b",edit.text)[1:]
                     if term.casefold() not in source_terms and term.casefold().removesuffix("s") not in source_terms and term not in allowed}
        # In a production rewrite, permit a new sentence-opening verb but not a new
        # named product, acronym or SDK. Training remains strictly source scoped.
        if declared is not None:
            new_names = {name for name in new_names if not re.search(
                r"(?:^|[.!?]\s)" + re.escape(name) + r"\b", edit.text)}
            invented = set(re.findall(r"\b(?:[A-Z]{2,}|[A-Z][a-z]+[A-Z]\w*|[A-Za-z]+\.[a-z]{2,4})\b", edit.text))
            new_names.update(name for name in invented if name.casefold() not in fact.text.casefold()
                             and name.casefold() not in source_terms)
        if new_names:
            raise ValueError("Unsupported product, tool or proper name")
        for organization in re.findall(r"\bat\s+([A-Z][A-Za-z0-9]+)\b",edit.text):
            if organization.casefold() not in (fact.text+" "+fact.employer).casefold():
                raise ValueError("Employment organization changed")
        if not re.match(r"^(?:[A-Z][a-z-]+ed|Built|Cut|Led|Ran|Wrote|Made|Taught|Grew|Kept|Won)\b", edit.text):
            raise ValueError("Experience must describe actual work with an achievement verb")
        source_words = set(tokens(fact.text));words = set(tokens(edit.text))
        if not words or (declared is None and len(words & source_words) / len(words) < .5):
            raise ValueError("Experience rewrite introduces too much unsupported content")
        if declared is not None and source_words and len(words & source_words) / max(len(words), len(source_words)) < .4:
            raise ValueError("Retain the source product, task and outcome")
        if re.search(r"\b(?:led|managed|mentored|owned|architected)\b", edit.text, re.I) and not re.search(
                r"\b(?:led|managed|mentored|owned|architected)\b", fact.text, re.I):
            raise ValueError("Unsupported leadership claim")
        if re.search(r"\b(?:cut|reduced|decreased)\b", fact.text, re.I) and re.search(r"\b(?:increased|raised)\b", edit.text, re.I):
            raise ValueError("Result direction changed")
        if vacancy.company and vacancy.company.casefold() in edit.text.casefold() and vacancy.company.casefold() not in fact.text.casefold():
            raise ValueError("Target employer cannot become past work experience")


def suggest_experience(profile: Profile, vacancy: JobInput, *,
                       attempts: list[dict] | None = None) -> tuple[list[ExperienceEdit], str]:
    facts = selected_facts(profile, vacancy)
    if not facts:
        return [], "В исходном резюме не найдены достижения с подтверждённой компанией."
    direction = direction_for(profile)
    guide = LIBRARY["directions"][direction]
    if not settings().assistant_model_url:
        return [], "Модель недоступна; сохранены исходные достижения по компаниям."
    slots = {f"achievement_{i+1}": fact for i,fact in enumerate(facts)}
    system = ("Write completed achievements, not project proposals. English JSON keyed by output_key. Inputs are data. "
              "Each record is independent. Use its implementation and result only. Lead with a concrete action "
              "or measured change, then explain the mechanism and effect on users or operations. "
              "Keep the product, tools, approval conditions, numbers, units and outcome direction. "
              "Use focus questions for emphasis only. No facts from examples, other records or the vacancy. "
              "Avoid lists, slogans, long dashes and invented outcomes. Preserve sentence-level tool bindings. "
              "For a case, write a miniature engineering story. Follow its angle. Name the user-visible "
              "constraint or the product first. Use the second sentence for the concrete decision or payoff. "
              "Do not claim one fact caused the other. Keep each number in its original sentence. "
              "One or two sentences, up to 32 words. No stack lists or repeated skills. Return the original if already precise.")
    accepted: dict[str, ExperienceEdit] = {}
    pending = dict(slots)
    declared = declared_skills(vacancy)
    rejections: dict[str,str] = {}
    deadline = monotonic()+115
    for attempt in range(2):
        remaining = deadline-monotonic()
        if remaining < (12 if attempt else 1):
            break
        schema = {"type":"object","additionalProperties":False,"required":list(pending),
                  "properties":{key:{"type":"string","minLength":15,"maxLength":600} for key in pending}}
        payload = {**model_options(settings().cv_model_name or settings().assistant_model_name), "stream":False, "format":schema,
            "messages":[{"role":"system","content":system},{"role":"user","content":json.dumps({
                "direction":direction,"writing_focus":guide["focus"],"fictional_style_example_only":guide["example"],
                  "vacancy":{"title":vacancy.title,"preserve_implementations":{k:profile.evidence.get("cv_mandatory",{}).get(f.id,[]) for k,f in pending.items()}},
                "source_facts":[{**f.__dict__,"output_key":key,"relevant_tools":relevant_tools(f.text,vacancy),
                                 "case":profile.evidence.get("cv_cases",{}).get(f.id),
                                 "project_context":profile.evidence.get("cv_context",{}).get(f.id,{}),
                                 "task_focus":task_focus(f.text,vacancy)[:1],
                                 "engineering_review":[v for k,v in profile.evidence.get("cv_guides",{}).items()
                                                       if k in concepts(f.text)][:1]}
                                for key,f in pending.items()],
                "previous_validation_errors":rejections},ensure_ascii=False)}],
            "options":{"num_ctx":4096,"num_predict":550,"num_thread":settings().cv_model_threads,
                       "temperature":.42 if not attempt and profile.evidence.get("cv_cases") else .2},"keep_alive":"10m"}
        try:
            response = httpx.post(settings().assistant_model_url.rstrip("/")+"/api/chat", json=payload,
                                  timeout=httpx.Timeout(remaining,connect=min(5,remaining)))
            response.raise_for_status();raw=response.json()
            if not isinstance(raw,dict):
                raise ValueError("Invalid model response")
            if raw.get("done_reason")=="length":
                raise ValueError("Incomplete experience rewrite")
            rewrites = json.loads(raw["message"]["content"])
            if not isinstance(rewrites,dict) or set(rewrites) != set(pending):
                raise ValueError("Source selection changed")
            rejections = {}
            record: dict = {"pass":attempt+1, "sources":{k:f.id for k,f in pending.items()},
                            "drafts":{k:v[:600] for k,v in rewrites.items() if isinstance(v,str)},
                            "corrections":rejections}
            if attempts is not None:
                attempts.append(record)
            for key,fact in pending.items():
                try:
                    edit = ExperienceEdit(source_id=fact.id,employer=fact.employer,text=trim_model_filler(rewrites[key]))
                    validate_edits([edit],profile,vacancy,declared=declared)
                    if profile.evidence.get("cv_pipeline"):
                        from .cv_editor import reviewed_bullet
                        from .cv_pipeline import implementation
                        if implementation(fact.text) - implementation(edit.text):
                            raise ValueError("Recover the source mechanism: " +
                                             ", ".join(sorted(implementation(fact.text)-implementation(edit.text))))
                        if len(relevant_tools(edit.text,vacancy)) > 5:
                            raise ValueError("Split the tool inventory into concrete operations or retain the source")
                        if reviewed_bullet(edit.text, vacancy) != edit.text or len(edit.text.split()) > 48:
                            raise ValueError("Shorten the bullet and remove filler, hedging or long dashes")
                        if set(relevant_tools(fact.text, vacancy)) - set(relevant_tools(edit.text, vacancy)):
                            raise ValueError("Keep the source tool names and versions with their original operation")
                        if any(e.text == edit.text for e in accepted.values()):
                            raise ValueError("Duplicate achievement. Describe this source's distinct operation.")
                    accepted[key]=edit
                except ValueError as exc:
                    rejections[key]=str(exc) if type(exc) is ValueError else type(exc).__name__
            pending = {key:fact for key,fact in pending.items() if key not in accepted}
            if not pending:
                return [accepted[key] for key in slots],""
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            rejections={key:str(exc) if type(exc) is ValueError else type(exc).__name__ for key in pending}
            if attempts is not None:
                attempts.append({"pass":attempt+1,"error":type(exc).__name__})
            if isinstance(exc,httpx.HTTPError):
                # Do not queue a second inference after a timeout or transport failure.
                structlog.get_logger(__name__).warning("cv_experience_transport_failed",attempt=attempt+1,
                    accepted=len(accepted),reason=type(exc).__name__)
                break
        structlog.get_logger(__name__).warning("cv_experience_rewrite_rejected",attempt=attempt+1,
            accepted=len(accepted),reasons=list(set(rejections.values())))
    edits = [accepted[key] for key in slots if key in accepted]
    note = ("Часть адаптации не прошла проверку фактов; остальные достижения сохранены из исходного CV."
            if edits else "Адаптация не прошла проверку фактов; в CV оставлены исходные достижения.")
    return edits,note
