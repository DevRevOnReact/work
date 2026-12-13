"""Run with python - < ... inside the app container. No applications, aggregate output only."""

import json
import re
import time
from jobpilot.db import SessionLocal
from jobpilot.models import Candidate
from jobpilot.domain import Profile, JobInput
from jobpilot.config import settings
from jobpilot.tailoring import resume_contexts
from jobpilot.cv_experience import direction_for, suggest_experience
from jobpilot.cv_pdf import prepare_pdf
from jobpilot.cv_role import RoleTerm, role_plan, term_present
from jobpilot.cv_review import _mechanisms, technical_error, interview_issues
from importlib.util import find_spec

new = bool(find_spec("jobpilot.cv_pipeline"))
print(settings().cv_model_name or settings().assistant_model_name, new, flush=True)
cases = [
    (
        "frontend",
        "Frontend Engineer",
        "React, TypeScript, React Query, Next.js and Storybook",
        "Prevent stale updates in an editor and reduce dashboard load times.",
    ),
    (
        "fullstack",
        "Full Stack Engineer",
        "Python, FastAPI, React, PostgreSQL, Stripe and SQLAlchemy",
        "Handle retries and payments, CRM imports and reporting.",
    ),
    (
        "fullstack",
        "Backend Engineer",
        "Python, PostgreSQL, Flask, Redis and FastAPI",
        "Design reporting APIs, tune queries and handle failed requests.",
    ),
    (
        "applied_ai",
        "AI Engineer",
        "Python, Pydantic, pgvector, OCR and CatBoost",
        "Classify requests, validate outputs, match receipts and predict shipment delays.",
    ),
    (
        "applied_ai",
        "Agentic Engineer",
        "Tool calling, structured outputs, pgvector, Pydantic and MCP",
        "Build support agents with operator approvals, retrieval and idempotent retries.",
    ),
]
with SessionLocal() as db:
    contexts = resume_contexts(db, Profile.model_validate(db.get(Candidate, 1).facts))
    sources = {direction_for(p): p for _, p in contexts}
    for direction, title, terms, brief in cases:
        job = JobInput(
            provider="manual",
            external_id=title,
            canonical_url="https://example.invalid/",
            title=title,
            company="Fixture",
            location="Remote",
            description=f"Requirements:\n{terms} required.\nResponsibilities:\n{brief}",
        )
        start = time.monotonic()
        p = sources[direction]
        if new:
            from jobpilot.cv_pipeline import prepare_context, final_review

            p, trace = prepare_context(db, p, job, contexts, online=True)
        edits, note = suggest_experience(p, job)
        blocks, report, pdf = prepare_pdf(p, job, role_plan(p, job), [e.model_dump() for e in edits])
        if new:
            final_review(trace, p, job, blocks, edits, pdf)
        bullets = [b.text for b in blocks if b.kind == "bullet"]
        # Freeze the denominator independently of either requirement extractor.
        req = [
            RoleTerm(
                "TanStack Query" if term == "React Query" else term,
                "TanStack Query" if term == "React Query" else term,
                terms,
                "required",
            )
            for term in re.split(", | and ", terms)
        ]

        def practical(text):
            return _mechanisms(text) or re.search(
                r"match scanned .+ to .+(?:dispatcher|manual review)|trained .+model.+(?:known|available) at prediction time"
                r"|documented .+ in Storybook|typed (?:request contracts|reporting plans)",
                text,
                re.I,
            )

        source_text = " ".join(x.resume_text for _, x in contexts)
        weak = r"\b(?:rigorous|seamless\w*|robust|to improve team consistency|to optimize performance|leverag\w*|utiliz\w*|cutting.edge)\b|[—–]"
        metrics = dict(
            role=title,
            seconds=round(time.monotonic() - start),
            required=len(req),
            ats=sum(term_present(t, " ".join(b.text for b in blocks)) for t in req),
            in_work=sum(any(term_present(t, b) for b in bullets) for t in req),
            practical=sum(
                any(term_present(t, b) and practical(b) and not interview_issues(b) for b in bullets)
                for t in req
            ),
            unsupported_pairs=sum(
                bool(re.search(r"cached frequent reads in Redis|retry tool calls", b, re.I))
                and not re.search(r"cached frequent reads in Redis|retry tool calls", source_text, re.I)
                for b in bullets
            ),
            technical_flags=sum(technical_error(b) for b in bullets),
            language_flags=sum(
                bool(interview_issues(b)) or len(b.split()) > 42 or bool(re.search(weak, b, re.I))
                for b in bullets
            ),
            duplicate=len(bullets) - len(set(bullets)),
            edits=len(edits),
            pages=report["quality"]["pages"],
        )
        if new:
            metrics.update(
                retrieved=len(trace["retrieved"]),
                docs=sum(bool(g.get("verified_terms")) for g in trace["research"]),
                repos=sum(len(g.get("repositories", [])) for g in trace["research"]),
                verified=sum(r["demonstrated"] for r in trace["final_matrix"] if r["modality"] == "required"),
            )
        print(json.dumps(metrics), flush=True)
