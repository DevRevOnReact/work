"""Idempotent defaults: existing searches and candidate preferences always win."""
import hashlib
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Candidate, Resume, SavedSearch, Source
from .searches import SearchFilters


def ensure_discovery_sources(db: Session) -> None:
    """Connect newly supported aggregators once; retain explicitly disabled rows."""
    for provider, board, company in [("linkedin", "public", "LinkedIn · публичные вакансии"),
                                      ("himalayas", "remote", "Himalayas · remote jobs")]:
        if db.scalar(select(Source.id).where(Source.provider == provider, Source.board == board)) is None:
            db.add(Source(provider=provider, board=board, company=company))
    db.flush()


def resume_filters(resume: Resume, record: dict[str, Any]) -> SearchFilters:
    from .domain import Profile
    from .matching_v3 import infer_direction
    from .title_match import resume_headline
    profile = Profile(resume_text=record.get("text", ""), resume_filename=resume.filename)
    direction = infer_direction(profile) if resume_headline(profile) else {
        "full-stack": "fullstack", "react-python-ai": "applied_ai", "frontend": "frontend"}.get(resume.variant, "backend")
    # Titles discover candidates. Content-based scoring determines their relevance.
    return SearchFilters.model_validate({"direction": direction, "skills_mode": "any", "work_mode": "remote", "posted_days": 30})


def ensure_resume_searches(db: Session, *, manual: bool = False) -> int:
    candidate = db.scalar(select(Candidate).where(Candidate.id == 1).with_for_update())
    if not candidate:
        return 0
    query = select(SavedSearch.resume_id)
    if manual:
        query = query.where(SavedSearch.status != "archived")
    existing = set(db.scalars(query))
    records = dict(candidate.facts.get("resumes", {}))
    created = 0
    for resume in db.scalars(select(Resume).where(Resume.storage_key != "").order_by(Resume.created_at)):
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
            resume_id=resume.id, filters=resume_filters(resume, record).model_dump(), enabled=not manual,
        ))
        existing.add(resume.id)
        created += 1
    candidate.facts = {**candidate.facts, "resumes": records}
    db.flush()
    if manual:
        return created
    from .search_policy import policy_for
    policy = policy_for(candidate.facts)
    if not any(s.filters.get("direction") == "backend" for s in db.scalars(select(SavedSearch))):
        preferred = next((r for r in db.scalars(select(Resume).where(Resume.storage_key != "")) if r.variant in {"full-stack", "react-python-ai"}
                          and not records.get(r.id, {}).get("search_retired")), None)
        if preferred:
            db.add(SavedSearch(name="Python backend · смежное направление", resume_id=preferred.id,
                filters=SearchFilters(direction="backend", work_mode="remote", posted_days=30).model_dump(),
                enabled=policy.adjacent_backend_enabled))
            created += 1
    return created


def search_defaults(resume: Resume, record: dict[str, Any]) -> dict[str, Any] | None:
    """Draft filters only. Unedited automatic searches retain broad discovery."""
    from .domain import Profile
    from .title_match import resume_headline

    if not record.get("text"):
        return None
    facts = record.get("facts") or {}
    filters = resume_filters(resume, record)
    headline = resume_headline(Profile(resume_text=record["text"])).split("|")[0].strip()
    if len(headline) > 90 or "@" in headline or "://" in headline:
        headline = ""
    aliases = {
        "frontend": "Frontend, Front-end, Front End, UI Engineer, React, Software Engineer",
        "backend": "Backend, Back-end, Back End, Software Engineer, Software Developer",
        "fullstack": "Fullstack, Full Stack, Full-stack, Software Engineer, Software Developer",
        "applied_ai": "AI, ML, Machine Learning, LLM, Applied Scientist",
    }
    titles = [headline, *aliases.get(filters.direction, "").split(", ")] if headline else []
    skills = ", ".join(dict.fromkeys(facts.get("skills") or []))
    if len(skills) > 300:
        skills = skills[:301].rsplit(", ", 1)[0][:300]
    return {
        "name": f"{Path(resume.filename).stem} · основной поиск"[:120],
        "headline": headline, "location": facts.get("location"), "years": facts.get("years_experience"),
        "filters": {**filters.model_dump(), "title": ", ".join(dict.fromkeys(titles)), "skills": skills},
    }
