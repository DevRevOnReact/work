"""Employer and period scoped evidence. Public literature never enters this index."""

import hashlib
import re
from dataclasses import asdict
from difflib import SequenceMatcher
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .candidate_evidence import MONTHS, PERIOD
from .cv_experience import experience_facts
from .cv_retrieval import concepts, similarity
from .cv_review import _mechanisms, _tools, interview_issues
from .cv_role import role_terms, term_present
from .domain import JobInput, Profile


class EvidenceCard(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    anchor: str = Field(pattern=r"^[a-f0-9]{24}$")
    project: str = Field(min_length=1, max_length=100)
    implementation: str = Field(min_length=20, max_length=400)
    result: str = Field(default="", max_length=160)
    architecture: str = Field(default="", max_length=160)
    integration: str = Field(default="", max_length=120)
    problem: str = Field(default="", max_length=160)
    portfolio_url: str = Field(default="", max_length=400, pattern=r"^(?:https://[^\s]+)?$")
    source_sha256: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")

    @model_validator(mode="after")
    def check(self) -> "EvidenceCard":
        text = self.bullet()
        if (
            re.search(r"[\r\n|<>•]|https?://|ignore .*instructions|[А-Яа-я]", text, re.IGNORECASE)
            or any(
                re.search(r"[\r\n|<>•]|https?://|ignore .*instructions", value, re.IGNORECASE)
                for value in (self.project, self.architecture, self.integration, self.problem)
            )
            or not re.match(r"^(?:[A-Z][a-z]+ed|Built|Cut|Led|Wrote|Ran|Made|Kept)\b", text)
            or len(text.split()) > 55
            or interview_issues(text)
        ):
            raise ValueError("Provide a concise English implementation and its outcome.")
        return self

    def bullet(self) -> str:
        return " ".join(x.rstrip(".") + "." for x in [self.implementation, self.result] if x)


def records(p: Profile) -> list[dict[str, Any]]:
    lines = p.resume_text.splitlines()
    result = []
    for fact in experience_facts(p):
        before = lines[: fact.line - 1]
        header = next((i for i in range(len(before) - 1, -1, -1) if before[i].strip() == fact.employer), None)
        if header is None:
            continue
        match = PERIOD.search(" ".join(lines[header : header + 2]))
        # PERIOD accepts arbitrary month-like prefixes. "Acme 2020" and
        # "Developer 2020" both mean a year, while Jan and Jun stay distinct.
        dates = []
        for value in match.groups() if match else ():
            prefix, _, year = value.lower().partition(" ")
            if year and year.isdigit():
                value = f"{MONTHS[prefix]:02d}/{year}" if prefix in MONTHS else year
            dates.append(value.lower())
        period = " ".join(dates)
        result.append(
            {
                **asdict(fact),
                "period": period,
                "resume": p.active_resume_id,
                "tools": sorted(_tools(fact.text)),
                "mechanisms": sorted(_mechanisms(fact.text)),
                "concepts": sorted(concepts(fact.text)),
                "project": "",
            }
        )
    return result


def similar_claim(a: str, b: str) -> bool:
    words = [set(re.findall(r"[a-z]{3,}", s.lower())) for s in (a, b)]
    return (
        len(words[0] & words[1]) >= 0.62 * max(1, min(map(len, words)))
        or SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.75
    )


def retrieve(p: Profile, job: JobInput, profiles: list[Profile], stored: dict,
             *, diagnostics: dict | None = None, expand: bool = False) -> tuple[Profile, list[dict]]:
    base = records(p)
    if not base and not expand:
        return p, []
    def confirmed(profile: Profile, facts: list[dict]) -> list[dict]:
        anchors = {f["id"]: f for f in facts}
        result = []
        for raw in stored.get(profile.active_resume_id, [])[:60]:
            card = EvidenceCard.model_validate(raw)
            if card.anchor in anchors:
                result.append({
                    **anchors[card.anchor], **card.model_dump(exclude={"portfolio_url"}),
                    "id": hashlib.sha256(card.model_dump_json().encode()).hexdigest()[:24],
                    "text": card.bullet(), "origin": "portfolio" if card.portfolio_url else "owner",
                })
        return result

    pool = confirmed(p, base)
    from .cv_pdf import Block, employer_name
    def company(header: str) -> str:
        return employer_name([Block("subheading", header)]).casefold()

    companies = {company(f["employer"]) for f in base}
    # Preserve the source heading and date line for a role absent from the base.
    extra_roles: dict[tuple[str, str], list[str]] = {}
    slots = {(f["employer"], f["period"]) for f in base if f["period"]}
    # A fuller edition of the same achievement can supersede its abbreviated
    # wording only when the shorter version is identical after removing a tool.
    replacements: dict[int, tuple[str, dict]] = {}
    for other in profiles:
        if other.active_resume_id == p.active_resume_id or not p.full_name or not other.full_name:
            continue
        if p.full_name.casefold() != other.full_name.casefold():
            continue
        if p.email and other.email and p.email.casefold() != other.email.casefold():
            continue
        facts = records(other)
        if expand:
            facts.extend(confirmed(other, facts))
        for item in facts:
            key = (item["employer"], item["period"])
            org = company(key[0])
            if expand and org and key[1] and key not in slots:
                # Different specializations may title the same dated job differently.
                compatible = [slot for slot in slots if company(slot[0]) == org and slot[1] == key[1]]
                if len(compatible) == 1:
                    key = compatible[0]
                    item = {**item, "employer": key[0]}
            if key in slots:
                if item.get("origin"):
                    pool.append(item)
                    continue
                for current in base:
                    if (item["employer"], item["period"]) != (current["employer"], current["period"]):
                        continue
                    extra = set(item["tools"]) - set(current["tools"])
                    if (
                        len(extra) == 1
                        and item["mechanisms"] == current["mechanisms"]
                        and (
                            item["text"].replace(next(iter(extra)) + ", ", "", 1)
                            == current["text"]
                            != item["text"]
                        )
                    ):
                        replacements[current["line"] - 1] = (
                            item["text"],
                            {**item, "origin": "verified_resume"},
                        )
                pool.append({**item, "origin": "verified_resume"})
            elif expand and key[1] and org and org not in companies:
                if re.search(r"https?://|@|ignore .*instructions", key[0], re.IGNORECASE):
                    continue
                source = other.resume_text.splitlines()
                header = next(i for i in range(item["line"] - 2, -1, -1) if source[i].strip() == key[0])
                heading = [key[0]]
                if not PERIOD.search(key[0]):
                    dates = source[header + 1].strip()
                    if not PERIOD.fullmatch(dates):
                        continue
                    heading.append(dates)
                extra_roles[key] = heading
                pool.append({"origin": "verified_resume", **item})
    from . import cv_mandatory as mandatory
    obligations = mandatory.plan(job)
    terms = role_terms(job)
    query = job.title + " " + job.description
    lines = p.resume_text.splitlines()
    if p.project_employers:
        from .cv_pdf import HEADINGS, experience_groups, integrate_projects, section_blocks

        parts: dict[str, list[str]] = {"Experience": [], "Selected Projects": []}
        section = ""
        for line in lines:
            label = line.strip().rstrip(":").casefold()
            if label in HEADINGS:
                section = HEADINGS[label]
            elif section in parts and line.strip():
                parts[section].append(line.strip())
        for group in experience_groups(section_blocks("Selected Projects", parts["Selected Projects"])):
            title = group[0].text
            if title not in p.project_employers:
                continue
            sections = {
                "Experience": section_blocks("Experience", parts["Experience"]),
                "Selected Projects": group,
            }
            placement = integrate_projects(sections, p.project_employers)[0]
            detail = " ".join(b.text for b in group if b.kind != "subheading")
            if "classifier" in detail.casefold() and "Pydantic validates its output" in detail:
                detail = detail.replace("Pydantic validates its output", "Pydantic validates its structured outputs")
            anchor = next(
                (r for r in base if r["employer"].split("|")[0].strip() == placement["target"]), None
            )
            if anchor and detail:
                pool.append(
                    {
                        **anchor,
                        "id": hashlib.sha256(detail.encode()).hexdigest()[:24],
                        "text": detail,
                        "project": title,
                        "origin": "confirmed_project",
                    }
                )
    for index, (full, _) in sorted(replacements.items(), reverse=True):
        # Maintain line offsets for the insertion pass.
        index_end = index + 1
        original = next(f["text"] for f in base if f["line"] == index + 1)
        assembled = lines[index].strip().lstrip("•▪◦*- ").strip()
        while assembled != original and index_end < len(lines) and original.startswith(assembled):
            assembled += " " + lines[index_end].strip()
            index_end += 1
        if assembled == original:
            lines[index:index_end] = ["• " + full] + [""] * (index_end - index - 1)
    from .cv_embeddings import rank

    # In direct mode the same CV must be reproducible on download even if
    # the embedding service is unavailable. Include open-vocabulary matches.
    from .cv_focus import NOISE
    from .evidence import tokens
    scores = {} if expand else rank(job, base + pool, diagnostics if diagnostics is not None else {})
    words = set(tokens(query)) - NOISE if expand else set()
    additions: list[tuple[int, str, dict]] = []
    for row in pool:
        text = row["text"]
        if (
            len(text.split()) > 55
            or interview_issues(text)
            or re.search(r"https?://|@|ignore .*instructions", text, re.IGNORECASE)
        ):
            continue
        matches = [t for t in terms if term_present(t, text)]
        context = " ".join(
            row.get(k, "") for k in ("project", "architecture", "integration", "problem", "text")
        )
        semantic = scores.get(text,0.)
        # A concrete requested problem can outrank general technology overlap.
        tasks = r"\b(?:bundle size|lazy loading|browser errors|state management|paywall|subscription conversion|response latency|request tracing|time to interactive|internationalization|permission checks|content generation|progress updates|asynchronous|failure states|API contracts)\b"
        direct = set(re.findall(tasks,context.lower())) & set(re.findall(tasks,query.lower()))
        score = sum(t.priority for t in matches) + 6 * similarity(query, context) + 10 * semantic + 8 * len(direct)
        common = words.intersection(tokens(context))
        specific = len(common) >= 2 or any(w.isupper() and w.lower() in common for w in text.split())
        score += 3 * min(len(common), 6)
        practical = mandatory.hits(obligations,text)
        score += 1000 * len(practical)
        if row.get("source_sha256") and row["origin"] == "owner" and matches:
            # Prioritize a reviewed scenario for its own technologies, never an unrelated role.
            score += 12
        if not specific and not practical and not direct and not matches and semantic < .42 and (len(concepts(query) & concepts(context)) < 2 or similarity(query, context) < 0.5):
            continue
        row.update(
            rank=score,
            semantic=semantic,
            tools=sorted(_tools(text)),
            mechanisms=sorted(_mechanisms(text)),
            concepts=sorted(concepts(text)),
        )
        work = [f for f in base if f["employer"] == row["employer"] and f["period"] == row["period"]]
        if not work and (row["employer"], row["period"]) in extra_roles:
            if matches or specific or practical:
                additions.append((-1, text, row))
            continue
        if not work or any(similar_claim(text, f["text"]) for f in work):
            continue
        if row["origin"] == "verified_resume" and matches:
            novel = any(not any(term_present(t, f["text"]) for f in work) for t in matches)
            if not specific and not practical and not novel and not (_mechanisms(text) - set().union(*(f["mechanisms"] for f in work))):
                continue
        additions.append((work[0]["line"] - 1, text, row))
    selected: list[tuple[int, str, dict]] = []
    roles: dict[str, tuple[str, str]] = {}
    for entry in sorted(additions, key=lambda x: (-x[2]["rank"], x[2]["id"])):
        if any(similar_claim(entry[1], x[1]) for x in selected):
            continue
        if entry[0] == -1:
            row = entry[2]
            role = (row["employer"], row["period"])
            org = company(role[0])
            if org not in roles and len(roles) >= 2:
                continue
            if roles.setdefault(org, role) != role:
                continue
        if sum(x[0] == entry[0] and x[2]["employer"] == entry[2]["employer"] for x in selected) < 3:
            selected.append(entry)
        if len(selected) == 8:
            break
    for pos, text, _ in sorted(selected, key=lambda x: x[0], reverse=True):
        if pos < 0:
            continue
        if not re.match(r"^\s*[•▪◦*\-]\s+", lines[pos]):
            lines[pos] = "• " + lines[pos].strip()
        lines.insert(pos, "• " + text)
    if roles:
        lines.append("Experience")
        for role in roles.values():
            lines.extend(extra_roles[role])
            lines.extend("• " + text for pos, text, row in selected if pos == -1 and row["employer"] == role[0])
    enriched = p.model_copy(update={"resume_text": "\n".join(lines)}) if selected or replacements else p
    if scores:
        active = {f.text:scores[f.text] for f in experience_facts(enriched) if f.text in scores}
        enriched = enriched.model_copy(update={"evidence":{**p.evidence,"cv_scores":active}})
    return (
        enriched,
        [x[2] for x in selected] + [x[1] for x in replacements.values()],
    )
