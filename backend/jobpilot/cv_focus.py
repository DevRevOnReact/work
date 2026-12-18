"""Deterministic vacancy relevance; no generated candidate claims."""
import re
from dataclasses import replace
from collections import defaultdict

from .domain import SKILL_ALIASES, JobInput, _detected
from .evidence import tokens
from .requirements import extract_requirements
from .task_rules import task_set
from .cv_role import role_terms, term_present
from . import cv_mandatory as mandatory

NOISE = set("build built develop developed implement implemented work working software engineer developer senior junior role "
            "required requirements responsibilities strong skills knowledge team company ability must candidate professional "
            "разработка разработчик работа требования опыт команда знание".split())


def measured_result(text: str) -> bool:
    """Versions and years alone don't make an outcome measurable."""
    return bool(re.search(r"\b(?:reduc\w*|cut|grew|increas\w*|improv\w*|accelerat\w*|sav\w*|shorten\w*|"
                          r"decreas\w*|lowered|rais\w*|сократ\w*|сниз\w*|увелич\w*)\b", text, re.I)
                and re.search(r"\d(?:[\d.,]+)?\s*(?:%|(?:ms|s|x|seconds?|hours?|days?|minutes?|MB|KB|мс)\b)", text, re.I))


class VacancyFocus:
    def __init__(self, vacancy: JobInput, *, contextual: bool = True):
        self.required = [replace(t, term=t.skill) for t in role_terms(vacancy) if t.modality == "required"]
        self.obligations = mandatory.plan(vacancy)
        self.skills: dict[str, float] = defaultdict(float)
        self.tasks: dict[str, float] = defaultdict(float)
        self.experience_required = False
        requirements = extract_requirements(vacancy.title, vacancy.description)
        for row in requirements:
            weight = {"required": 6., "unclear": 4., "preferred": 2.}[row["modality"]]
            if row["category"] == "technology":
                for skill in row["alternatives"]:
                    self.skills[skill] = max(self.skills[skill], weight)
            elif row["category"] == "task":
                self.tasks[row["normalized"]] = max(self.tasks[row["normalized"]], weight / 2)
            elif row["category"] == "experience":
                self.experience_required = True
        query = " ".join(dict.fromkeys(row["quote"] for row in requirements)) or vacancy.description
        self.words = set(tokens(vacancy.title + " " + query)) - NOISE
        self.ai = contextual and bool(re.search(r"\b(?:ai|llm|ml)\b|machine learning", vacancy.title, re.I))
        self.api = contextual and bool(re.search(r"\bpython\b|back[ -]?end|full[ -]?stack|platform", vacancy.title, re.I))
        self.frontend = contextual and bool(re.search(r"front[ -]?end|\breact\b", vacancy.title, re.I))

    def score(self, text: str) -> float:
        skills = _detected(text, SKILL_ALIASES)
        tasks = task_set(text)
        # Short vacancy descriptions often name the task without the exact tool in the resume.
        domain = 0
        if self.ai and re.search(r"\bLLM\b|\bRAG\b|assistant|classifier|provider callbacks|model output|generation jobs", text, re.I):
            domain += 9
        if self.frontend and re.search(r"dashboard|components?|render|checkout|editor|code reviews?", text, re.I):
            domain += 3
        if self.api and re.search(r"endpoints?|payment|transaction|retries|background jobs|request IDs?|query|queries", text, re.I):
            domain += 3
        return (domain + sum(weight for skill, weight in self.skills.items() if skill in skills)
                + sum(weight for task, weight in self.tasks.items() if task in tasks)
                + (6 if self.experience_required and re.search(r"\d[\d.+ ]*\s*(?:years?|лет|года?)", text, re.I) else 0)
                + min(8, len(self.words & (set(tokens(text)) - NOISE))) * .25)

    def select_experience(self, texts: list[str], limit: int, budget: int,
                          semantic: dict[str,float] | None = None) -> list[int]:
        """Favor complementary evidence within one employer, keeping stable ties."""
        if not self.obligations and not self.required and not semantic and not any(map(measured_result, texts)):
            return self.select(texts, limit, budget, fallback=True)
        scores = [self.score(text) + 10 * max(0., (semantic or {}).get(text,0.)-.22) for text in texts]
        matches = [{t.skill for t in self.required if term_present(t, text)} for text in texts]
        tasks = [mandatory.hits(self.obligations, t) for t in texts]
        # Preserve vacancy-relevant outcomes even when several short stack
        # mentions would otherwise crowd them out of this employer's section.
        impact = [measured_result(text) and scores[i] > 0 for i, text in enumerate(texts)]
        satisfied: set[str] = set()
        remaining = set(range(len(texts)))
        covered: set[str] = set()
        selected: list[int] = []
        while remaining and len(selected) < limit:
            def priority(i: int) -> tuple[int, float, int]:
                bonus = 8 * min(2, len(matches[i] - covered))
                return len(tasks[i] - satisfied), scores[i] + bonus + (10 if impact[i] else 0), -i
            best = max(remaining, key=priority)
            remaining.remove(best)
            if selected and (len(texts[best]) > budget or (scores[best] <= 0 and not matches[best] and not tasks[best])):
                continue
            selected.append(best)
            satisfied.update(tasks[best])
            covered.update(matches[best])
            budget -= len(texts[best])
        return selected

    def select(self, texts: list[str], limit: int, budget: int, *, fallback: bool = False) -> list[int]:
        scores = [self.score(text) for text in texts]
        ranked = sorted(range(len(texts)), key=lambda i: (-scores[i], -int(measured_result(texts[i])), i))
        selected: list[int] = []
        used = 0
        for i in ranked:
            if len(selected) >= limit:
                break
            if scores[i] <= 0 and not (fallback and not selected):
                continue
            if used + len(texts[i]) > budget and selected:
                continue
            selected.append(i)
            used += len(texts[i])
        return selected


def sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-ZА-Я])", text) if part.strip()]
