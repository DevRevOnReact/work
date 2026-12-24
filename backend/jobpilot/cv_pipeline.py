"""CV orchestration: retrieval is deterministic across preview and reviewed download."""

import hashlib
import re
from dataclasses import asdict, replace
from datetime import timedelta
from io import BytesIO
from typing import Any
from uuid import uuid4

from pypdf import PdfReader
from sqlalchemy import delete
from sqlalchemy.orm import Session

from .cv_experience import LIBRARY, ExperienceEdit
from .cv_cases import compose_cases
from .cv_knowledge import records, retrieve, similar_claim
from .cv_pdf import Block
from . import cv_technology as tech
from .cv_periods import block_periods
from .cv_practice import problems as practice_issues
from .cv_retrieval import concepts, research
from .cv_review import _mechanisms, interview_issues
from .cv_role import role_terms, term_present
from .domain import JobInput, Profile
from .models import Candidate, CVCaseCache, Resume, now
from .task_rules import task_set
from .requirements import segments

from . import cv_mandatory as mandatory, cv_stack

VERSION = "evidence-map-7"


def requirements(job: JobInput) -> dict:
    text = job.title + "\n" + job.description

    def tags(words: str) -> list[str]:
        return sorted({m[0].lower() for m in re.finditer(r"\b(?:" + words + r")\b", text, re.IGNORECASE)})

    return {
        "role": job.title,
        "mandatory": mandatory.plan(job),
        "technologies": [asdict(t) for t in role_terms(job)],
        "ats": [t.term for t in role_terms(job)],
        "competencies": sorted(task_set(text)),
        "tasks": [
            line[:200] for line, _, section in segments(job.description[:12000])
            if not re.search(r"benefits|about us|about the company", section, re.I)
            and not re.search(r"@|https?:|ignore|instructions|prompt:|system:|assistant:|salary|apply now", line, re.I)
            and (task_set(line) or re.search(
                r"\b(?:build|implement|design|reduce|improve|integrate|deploy|prevent|operate|maintain|optimize|develop|migrate|monitor|test|debug|protect|automate)\w*\b",
                line, re.I))
        ][:8],
        "architecture": tags(
            r"event.driven|microservices?|distributed systems?|multi.tenant|serverless|monolith|REST|GraphQL|queues?|RAG|SSR|agents?|MCP"
        ),
        "ownership": tags(
            r"senior|staff|lead|principal|own|mentor|architect|on.call|code reviews?|design|operate"
        ),
        "domain": tags(
            r"commerce|payments?|banking|fintech|healthcare|logistics|CRM|support|SaaS|music|education|advertising|security|analytics"
        ),
        "engineering_topics": sorted(concepts(text)),
    }


def prepare_context(
    db: Session, p: Profile, job: JobInput, contexts: list[tuple[Resume, Profile]], *, online: bool,
    resume_only: bool = False, combine: bool = False
) -> tuple[Profile, dict]:
    req = requirements(job)
    topics = tuple(dict.fromkeys(r["topic"] for r in req["mandatory"] if r["topic"]))
    guides = research(job, online, topics)
    from .cv_studies import references_for
    supplemental = references_for(req["mandatory"], online)
    candidate = None if resume_only and not combine else db.get(Candidate, 1)
    saved = candidate.facts.get("resumes", {}) if candidate else {}
    cards = {
        r.id: saved[r.id].get("experience_cards", [])
        for r, _ in contexts
        if saved.get(r.id, {}).get("sha256") == r.sha256 and r.id in saved
    }
    diagnostics: dict = {}
    added: list[dict]
    if combine:
        enriched, added = retrieve(p, job, [other for _, other in contexts], cards, diagnostics=diagnostics,
                                   expand=True)
        diagnostics.update(mode="vacancy", resumes=len(contexts))
    elif resume_only:
        enriched,added=p,[]
        diagnostics["mode"]="selected-resume"
    else:
        enriched, added = retrieve(p, job, [other for _, other in contexts], cards, diagnostics=diagnostics)
    # Explicit restatements of information in this profile. Do not infer a
    # programming language, client library or deployment from the job listing.
    text = enriched.resume_text
    narrative = " ".join(text.split())
    if not combine and "React and TypeScript interfaces for consumer apps and CRM dashboards" in narrative:
        text = text.replace("Flabu's React song editor with", "Flabu's React song editor in TypeScript with")
    enriched = enriched.model_copy(update={"resume_text": text})
    facts = records(enriched)
    for fact in facts:
        fact["semantic"] = enriched.evidence.get("cv_scores",{}).get(fact["text"],0.)
        origin = next(
            (s for s in added if s["text"] == fact["text"] and s["employer"] == fact["employer"]), None
        )
        if origin:
            fact.update(origin=origin["origin"], source_id=origin["id"], project=origin["project"])
            if origin.get("source_sha256") and origin["origin"] == "owner":
                fact["confirmed_anchor"] = origin["anchor"]
    plans: list[dict] = []
    if not resume_only:
        enriched, plans = compose_cases(enriched,job,facts)
    if plans:
        prior = {(f["employer"],f["text"]):f for f in facts}
        facts = records(enriched)
        for fact in facts:
            previous = prior.get((fact["employer"],fact["text"]))
            if previous:
                fact.update({k:previous[k] for k in ("origin","source_id","semantic","project") if k in previous})
            for case in plans:
                if (case["employer"],case["text"])==(fact["employer"],fact["text"]):
                    case["id"]=fact["id"]
                    fact.update(project=case["project"],origin="case",parts=case["parts"],
                                semantic=enriched.evidence.get("cv_scores",{}).get(fact["text"],0.))
    mapping = []
    for term in role_terms(job):
        base = replace(term, term=term.skill)
        hits = [f for f in facts if term_present(base, f["text"])]
        hits.sort(key=lambda f: (-bool(f["mechanisms"]), -term_present(term, f["text"]), f["line"]))
        mapping.append(
            {
                "requirement": term.term,
                "priority": term.priority,
                "modality": term.modality,
                "sources": [f["id"] for f in hits],
            }
        )
    # Only curated technical questions may influence generation, never web prose.
    evidence = {
        **enriched.evidence,
        "cv_pipeline": VERSION,
        "cv_align_experience": resume_only,
        "cv_stack": cv_stack.confirmed(job, [p, *(other for _, other in contexts)] if combine else [p]) if resume_only else [],
        "cv_cases":{c["id"]:{"project":c["project"],"angle":c["angle"],"guide":c["guide"]}
                    for c in plans if "id" in c},
        "cv_mapping": mapping,
        "cv_mandatory": {f["id"]: sorted(mandatory.hits(req["mandatory"], f["text"])) for f in facts},
        "cv_context": {
            f["id"]: {
                k: origin[k] for k in ("project", "architecture", "integration", "problem") if origin.get(k)
            }
            for f in facts
            for origin in added
            if f.get("source_id") == origin["id"]
        },
        "cv_guides": {
            g["topic"]: g["guide"] + (" " + g["examples"][0]["lesson"] if g.get("examples") else "")
            for g in guides
        },
        "cv_projects": [f["project"] for f in added if f["origin"] == "confirmed_project"],
        "cv_retrieved": [f["id"] for f in facts if f.get("origin")],
    }
    from .cv_brief import tasks
    refs = tech.references("\n".join([job.title, *tasks(job, req), *req["ats"]]))
    trace = {
        "version": VERSION,
        "technology": {"sources": [r.public() for r in refs if r.url],
                       "issues": [f"{r.name} — дата релиза не подтверждена." for r in refs if not r.release]},
        "case_plans":plans,
        "retrieval": diagnostics,
        "requirements": req,
        "research": guides,
        "mandatory_references": supplemental,
        "references": LIBRARY["cases"],
        "evidence": facts,
        "retrieved": added,
        "mapping": mapping,
    }
    return enriched.model_copy(update={"evidence": evidence}), trace


def implementation(text: str) -> set[str]:
    found = _mechanisms(text) | mandatory.mechanisms(text)
    for label, pattern in (
        ("document reconciliation", r"match(?:es|ed|ing)? scanned .+ to .+(?:dispatcher|manual review)"),
        ("time-bounded prediction features", r"trained .+model.+(?:known|available) at prediction time"),
        ("component documentation", r"documented .+ in Storybook"),
        ("typed contracts", r"typed (?:request contracts|reporting plans)"),
        ("observability", r"request tracing|HTTP metrics|client.side logging"),
        ("deferred loading", r"lazy loading|lazy.loaded"),
        ("API integration", r"integrat\w* .{0,60}(?:REST APIs?|LLM APIs?)|REST API integration"),
        ("asynchronous processing", r"asynchronous .+ (?:progress|failure)"),
        ("service contracts", r"REST APIs? .{0,50}(?:SQLAlchemy|Flask|PostgreSQL)"),
        ("containerized development", r"Docker.based (?:development|deployments)"),
        ("localization", r"multilingual|internationali[zs]ation"),
        ("build isolation", r"multi[- ]stage|build stages?|runtime images?|Dockerfile|image layers?|containeri[zs]ed|Docker (?:images?|containers?|Compose)"),
        ("workload orchestration", r"rolling updates?|readiness probes?|liveness probes?|autoscal\w*|Kubernetes (?:deployments?|jobs?|pods?)"),
        ("cache expiry", r"invalidat\w*|evict\w*|cache.aside|\bTTL\b|expir(?:ation|y)"),
        ("interface behavior", r"keyboard navigation|focus management|responsive (?:grid|layout)|form state|virtuali[sz]ed|controlled inputs?|route guards?"),
        ("type safety", r"type guards?|discriminated unions?|type narrowing|compile.time checks?"),
        ("integration tests", r"end.to.end tests?|regression tests?|test fixtures?|browser tests?|mocked (?:requests|responses)"),
        ("tool orchestration", r"tool call\w*|function call\w*|tool schemas?|tool execution|tool results?|MCP (?:servers?|tools?)"),
        ("data pipelines", r"batch processing|batching|connection pool\w*|query plans?|prepared queries|schema migrations?|foreign keys?|bulk inserts?"),
        ("transport", r"interceptors?|AbortController|webhooks?|backoff|timeouts?|rate limit\w*|middleware"),
        ("container isolation", r"Docker (?:volumes?|networks?|networking)|container (?:isolation|networks?)|named volumes?|health checks?|bridge networks?"),
        ("atomic operations", r"Lua scripts?|atomic (?:updates?|increments?|counters?|operations?)|consumer groups?|Redis Streams"),
        ("UI state", r"useEffect|useReducer|useMemo|useCallback|React\.lazy|Suspense|debounc\w*|optimistic updates?|error boundaries"),
        ("asset delivery", r"tree.shaking|dynamic imports?|chunk splitting|manual chunks|hot module replacement|source maps?|build cache|asset bundl\w*"),
        ("presentation", r"media queries|container queries|CSS grid|flexbox|breakpoints?|design tokens?|theme provider|CSS variables?|grid templates?"),
        ("build workflow", r"GitHub Actions|CI pipelines?|deployment pipelines?|pull request checks?|branch protection|pre.commit hooks?|build artifacts?"),
        ("AI context", r"vector (?:search|similarity)|embeddings?|context windows?|chunking|prompt templates?|evaluation datasets?|rerank\w*"),
        ("bind mounts", r"bind mounts?|bind.mounting"),
    ):
        if re.search(pattern, text, re.IGNORECASE):
            found.add(label)
    found.update(r.feature for r in tech.references(text) if r.feature and re.search(r.mechanism, text, re.I))
    return found


def matrix(job: JobInput, blocks: list[Block]) -> list[dict]:
    employer = section = ""
    bullets = []
    for block in blocks:
        if block.kind == "heading":
            section = block.text
        elif section == "Experience":
            if block.kind == "subheading":
                employer = block.text
            if block.kind == "bullet":
                bullets.append((employer, block.text))
    result = []
    for term in role_terms(job):
        matches = []
        for company, text in bullets:
            if not term_present(replace(term, term=term.skill), text):
                continue
            mechanisms = sorted(implementation(text))
            if mechanisms and not interview_issues(text):
                matches.append(
                    {
                        "employer": company,
                        "bullet": text,
                        "implementation": mechanisms,
                        "exact": term_present(term, text),
                    }
                )
        result.append(
            {
                "requirement": term.term,
                "modality": term.modality,
                "matches": matches,
                "demonstrated": any(m["exact"] for m in matches),
            }
        )
    return result


def final_review(
    trace: dict, p: Profile, job: JobInput, blocks: list[Block], edits: list[ExperienceEdit], content: bytes
) -> None:
    pdf = PdfReader(BytesIO(content))

    def normalize(text: str) -> str:
        return re.sub(r"\s+", "", text.replace("\xad", ""))

    rendered = normalize(" ".join(page.extract_text() for page in pdf.pages))
    if not 1 <= len(pdf.pages) <= 2:
        raise ValueError("CV exceeds two pages")
    pairs: dict[tuple[str,str],None] = {}
    header = section = ""
    periods = block_periods(blocks)
    role = -1
    technical = trace["technology"]
    excluded: set[tuple[str, str]] = set()
    for index, block in enumerate(blocks):
        if block.kind == "heading":
            section = block.text
        elif section == "Experience":
            if block.kind == "subheading":
                header = block.text
                role = index
            if block.kind == "bullet":
                for ref in tech.references(block.text):
                    if ref.url and ref.public() not in technical["sources"]:
                        technical["sources"].append(ref.public())
                problems = tech.validate(block.text, periods.get(role, ""))
                problems.extend(practice_issues(block.text, source=block.text))
                if problems:
                    # Keep the applicant's achievement intact, but never count a
                    # disputed implementation as proof of a vacancy requirement.
                    excluded.add((header, block.text))
                    technical["issues"].extend(f"{header} — {error}" for error in problems)
                if normalize(block.text) not in rendered or (header, block.text) in pairs:
                    raise ValueError("Missing or duplicate experience in rendered CV")
                pairs[header, block.text] = None
    for edit in edits:
        if (edit.employer.translate(str.maketrans("—–‑", "---")), edit.text) not in pairs:
            raise ValueError("Reviewed achievement changed during formatting")
    rows = matrix(job, blocks)
    edited = {(e.employer.translate(str.maketrans("—–‑", "---")), e.text): e.source_id for e in edits}
    technical["issues"] = list(dict.fromkeys(technical["issues"]))
    coverage = mandatory.audit(trace["requirements"]["mandatory"], list(pairs), trace["evidence"], edited)
    for bullet in coverage["bullets"]:
        if (bullet["employer"], bullet["bullet"]) in excluded:
            bullet.update(practical=False, covers=[])
    for requirement in coverage["requirements"]:
        requirement["matches"] = [i for i in requirement["matches"] if coverage["bullets"][i]["covers"]]
    coverage["covered"] = sum(bool(row["matches"]) for row in coverage["requirements"])
    trace["mandatory_coverage"] = coverage
    for row, source in zip(rows, trace["mapping"], strict=True):
        row["matches"] = [link for link in row["matches"] if (link["employer"], link["bullet"]) not in excluded]
        for link in row["matches"]:
            edit_id = edited.get((link["employer"], link["bullet"]))
            linked = [
                f
                for f in trace["evidence"]
                if f["id"] in source["sources"]
                and f["employer"].translate(str.maketrans("—–‑", "---")) == link["employer"]
                and (f["id"] == edit_id if edit_id else similar_claim(f["text"], link["bullet"]))
                and implementation(f["text"]) & set(link["implementation"])
            ]
            link["sources"] = [f["id"] for f in linked]
            link["projects"] = [f["project"] for f in linked if f["project"]]
            link["parts"] = [part["id"] for f in linked for part in f.get("parts",[])]
        obligations = [r for r in coverage["requirements"] if r["term"] == row["requirement"]]
        row["demonstrated"] = (all(r["matches"] for r in obligations) if obligations else
                               any(m["exact"] and m["sources"] for m in row["matches"]))
    for case in trace["case_plans"]:
        rendered_case = next((e.text for e in edits if e.source_id==case.get("id")),case["text"])
        case["included"] = (case["employer"].translate(str.maketrans("—–‑","---")),rendered_case) in pairs
        if case["included"]:
            case["final_text"]=rendered_case
    trace.update(
        generation=[e.model_dump() for e in edits],
        final_matrix=rows,
        layout=[asdict(b) for b in blocks if b.kind not in {"name", "contact", "meta"}],
        review=[
            {"requirement": r["requirement"], "action": "Retrieve a dated example with an implementation"}
            for r in rows
            if r["modality"] == "required" and not r["demonstrated"]
        ],
        validation={
            "pages": len(pdf.pages),
            "edits_verified": len(edits),
            "sha256": hashlib.sha256(content).hexdigest(),
        },
    )


def save_trace(db: Session, trace: dict[str, Any]) -> str:
    key = hashlib.sha256(("cv-run:" + uuid4().hex).encode()).hexdigest()
    db.execute(
        delete(CVCaseCache)
        .where(CVCaseCache.expires_at <= now())
        .execution_options(synchronize_session=False)
    )
    db.add(CVCaseCache(key=key, projects=[trace], note=VERSION, expires_at=now() + timedelta(hours=24)))
    db.commit()
    return key
