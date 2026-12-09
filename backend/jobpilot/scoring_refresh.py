"""Idempotent v3 upgrade that retains source data and custom preferences."""
import hashlib
from sqlalchemy import select
from sqlalchemy.orm import Session
from .domain import JobInput, evaluate
from .matching import SCORING_VERSION
from .models import Candidate, Resume, SavedSearch, SearchNotification, Source, TopVacancy
from .resumes import verified_resume
from .search_setup import resume_filters
from .searches import SearchFilters, make_results, search_profile
from .search_policy import policy_for
from .top_vacancies import save_top_vacancies

LEGACY_TITLES = {
    "Frontend, Front-end, Front end", "Full Stack, Fullstack, Full-stack",
    "Full Stack, Fullstack, Full-stack, Software Engineer, Product Engineer, Backend, Back-end, Back end",
    "Full Stack, Fullstack, Full-stack, Software Engineer, Product Engineer",
    "Frontend, Front-end, Front end, UI Engineer, Web Engineer, Web Developer, Product Engineer, Software Engineer",
    "AI, ML, Machine Learning, LLM, Applied, Software Engineer, Product Engineer, Backend, Full Stack, Full-stack, Fullstack",
}


def refresh_search_scoring(db: Session, candidate: Candidate) -> None:
    if candidate.facts.get("search_scoring_version") == SCORING_VERSION:
        return
    # GetYourGuide moved its public board. Retain the old source/history and the user's disabled state.
    old_board = db.scalar(select(Source).where(Source.provider == "greenhouse", Source.board == "getyourguide"))
    if old_board and old_board.enabled:
        replacement = db.scalar(select(Source).where(Source.provider == "ashby", Source.board == "getyourguide"))
        if replacement is None:
            db.add(Source(provider="ashby", board="getyourguide", company=old_board.company, enabled=True))
        old_board.enabled = False
    records = dict(candidate.facts.get("resumes", {}))
    previous_skills = {key: ", ".join(record.get("facts", {}).get("skills", []))[:300] for key, record in records.items()}
    updates = {}
    for resume_id, record in list(records.items()):
        if not record.get("text"):
            continue
        resume = db.get(Resume, resume_id)
        if not resume:
            continue
        try:
            parsed = verified_resume(db, resume, records)
        except (OSError, ValueError):
            continue
        facts, warnings = parsed.facts, parsed.warnings
        if candidate.facts.get("active_resume_id") == resume_id:
            for field, value in facts.items():
                if candidate.facts.get(field) == record.get("facts", {}).get(field):
                    updates[field] = value
        records[resume_id] = {**record, "facts": facts, "warnings": warnings}
    candidate.facts = {**candidate.facts, **updates, "resumes": records, "search_scoring_version": SCORING_VERSION}
    db.flush()
    searches = {search.id: search for search in db.scalars(select(SavedSearch))}
    for search in searches.values():
        resume = db.get(Resume, search.resume_id)
        if resume and search.name.endswith("· основной поиск"):
            defaults = resume_filters(resume, records.get(resume.id, {}))
            current = SearchFilters.model_validate(search.filters)
            if current.model_dump(exclude={"direction"}) == defaults.model_dump(exclude={"direction"}):
                search.filters = {**search.filters, "direction": defaults.direction}
        if resume and search.name.endswith("· основной поиск") and search.filters.get("title") in LEGACY_TITLES:
            defaults = resume_filters(resume, records.get(resume.id, {}))
            changed = {"title": "", "direction": defaults.direction}
            if search.filters.get("skills") == previous_skills.get(resume.id) and search.filters.get("skills_mode") == "any":
                changed["skills"] = ""
            search.filters = {**search.filters, **changed}
        try:
            search_profile(db, search.resume_id)
            jobs = [JobInput.model_validate(item) for item in search.results]
            refreshed, count = make_results(db, search, jobs, persist=True, window_days=policy_for(candidate.facts).initial_days)
            search.results, search.result_count = refreshed, count
            save_top_vacancies(db, search, refreshed)
        except ValueError:
            continue
    from .assessment_store import save_assessments
    profiles = {}
    for row in list(db.scalars(select(TopVacancy))):
        top_search = searches.get(row.search_id)
        if top_search is None:
            continue
        if row.resume_id != top_search.resume_id:
            continue  # A saved historical card must retain its original whole-resume assessment.
        if row.data.get("explanation", {}).get("scoring_version") == SCORING_VERSION:
            continue
        try:
            from .assessment_store import record_id
            from .models import VacancyRecord
            source = db.get(VacancyRecord, record_id(row.data))
            job = JobInput.model_validate(source.data if source else row.data)
            if top_search.resume_id not in profiles:
                profiles[top_search.resume_id] = search_profile(db, top_search.resume_id)
            result = evaluate(job, profiles[top_search.resume_id])
            row.data = {**row.data, "score": result["score"], "score_min": result["score_min"], "score_max": result["score_max"],
                        "category": result["category"], "eligibility": result["eligibility"], "explanation": result}
            row.score = result["score"]
            save_assessments(db, top_search, [(job, result, "active" if job.published_at else "unknown_date")])
            from .assessment_store import record_id
            from .score_rules import shared_context_hash
            selected_resume = db.get(Resume, row.resume_id)
            result.update(shared_context_hash=shared_context_hash(candidate.facts),
                          resume_sha256=selected_resume.sha256 if selected_resume else None)
            row.data = {**row.data, "vacancy_id": record_id(job), "explanation": result}
            key = hashlib.sha256(f"telegram-top-v1:{job.canonical_url}".encode()).hexdigest()
            pending = db.get(SearchNotification, key)
            if pending and pending.status == "pending":
                pending.status = "superseded"
        except ValueError:
            continue
