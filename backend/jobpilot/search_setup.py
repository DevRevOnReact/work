"""Idempotent defaults: existing searches and candidate preferences always win."""
import hashlib
import re
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Candidate, Resume, SavedSearch
from .searches import SearchFilters


def resume_filters(resume: Resume, record: dict[str, Any]) -> SearchFilters:
    text = record.get("text", "")
    headline = " ".join(text.splitlines()[:12]).casefold()
    variant = resume.variant
    direction = "applied_ai" if re.search(r"\b(?:ai[/ -]ml|applied ai|ai engineer|ml engineer|llm|machine learning)\b", headline) else (
        "fullstack" if variant in {"full-stack", "react-python-ai"} or re.search(r"full[ -]?stack", headline) else
        "frontend" if variant == "frontend" or re.search(r"front[ -]?end", headline) else "backend")
    # Titles discover candidates. Content-based scoring determines their relevance.
    return SearchFilters.model_validate({"direction": direction, "skills_mode": "any", "work_mode": "remote", "posted_days": 30})


def ensure_resume_searches(db: Session) -> int:
    candidate = db.scalar(select(Candidate).where(Candidate.id == 1).with_for_update())
    if not candidate:
        return 0
    existing = set(db.scalars(select(SavedSearch.resume_id)))
    records = dict(candidate.facts.get("resumes", {}))
    created = 0
    for resume in db.scalars(select(Resume).order_by(Resume.created_at)):
        record = records.get(resume.id, {})
        if record.get("search_retired"):
            continue  # Retained historical artifacts must not recreate an automatic search.
        if resume.id not in existing and not record.get("text"):
            # Rehydrate pre-search uploads from their stored artifact, without activating them.
            from .resumes import MAX_UPLOAD_BYTES, parse_resume
            from .resume_storage import read_file
            try:
                content = read_file(db, resume)
                if len(content) <= MAX_UPLOAD_BYTES and hashlib.sha256(content).hexdigest() == resume.sha256:
                    parsed = parse_resume(content, resume.filename)
                    record = {"text": parsed.text, "facts": parsed.facts, "warnings": parsed.warnings}
                    records[resume.id] = record
            except (OSError, ValueError):
                pass
        if resume.id in existing or not record.get("text"):
            continue
        db.add(SavedSearch(
            name=f"{Path(resume.filename).stem} · основной поиск"[:120],
            resume_id=resume.id, filters=resume_filters(resume, record).model_dump(), enabled=True,
        ))
        existing.add(resume.id)
        created += 1
    candidate.facts = {**candidate.facts, "resumes": records}
    db.flush()
    from .search_policy import policy_for
    policy = policy_for(candidate.facts)
    if not any(s.filters.get("direction") == "backend" for s in db.scalars(select(SavedSearch))):
        preferred = next((r for r in db.scalars(select(Resume)) if r.variant in {"full-stack", "react-python-ai"}
                          and not records.get(r.id, {}).get("search_retired")), None)
        if preferred:
            db.add(SavedSearch(name="Python backend · смежное направление", resume_id=preferred.id,
                filters=SearchFilters(direction="backend", work_mode="remote", posted_days=30).model_dump(),
                enabled=policy.adjacent_backend_enabled))
            created += 1
    return created
