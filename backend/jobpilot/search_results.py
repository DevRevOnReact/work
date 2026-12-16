"""Cross-resume view. Keep a whole assessment and its matching resume together."""
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Candidate, SavedSearch, SearchAssessment, VacancyRecord, now
from .score_rules import ranking_key
from .searches import SearchFilters, manual_review_reason
from .top_vacancies import publication
from .vacancy_identity import deduplicate_results
from .vacancy_review import apply_decisions


def current_listing(job: dict[str, Any], days: int, at: datetime) -> bool:
    expiry = publication(job.get("expires_at"))
    if (expiry and expiry <= at) or job.get("verification_status") in {"closed", "not_listed_in_primary_feed"}:
        return False
    published = publication(job.get("published_at"))
    if not published:
        return not days
    return published <= at and (not days or published >= at - timedelta(days=days))


def manual_candidates(db: Session, at: datetime, retired: set[str]) -> list[dict[str, Any]]:
    """Select plausible active leads from completed searches for a separate manual review."""
    a = SearchAssessment
    query = (select(a, VacancyRecord, SavedSearch.filters)
        .join(VacancyRecord, VacancyRecord.id == a.vacancy_id)
        .join(SavedSearch, SavedSearch.id == a.search_id)
        .where(SavedSearch.status == "complete", SavedSearch.resume_id == a.resume_id,
               a.evaluated_at >= SavedSearch.started_at, a.category.in_(["clarify", "low"]), a.pool == "active",
               a.explanation["recommendable"].as_boolean().is_(False),
               a.explanation["breakdown"]["role"].as_integer() >= 7,
               a.explanation["breakdown"]["stack"].as_integer() >= 4)
        .order_by(a.search_id, a.vacancy_id))
    items = []
    for row in db.execute(query):
        assessment, record, saved = row[0], row[1], row[2]
        if assessment.resume_id in retired:
            continue
        e = assessment.explanation
        filters = SearchFilters.model_validate(saved)
        reason = manual_review_reason(e)
        if (not reason or e.get("source_revision") != record.content_hash
                or (filters.eligibility and filters.eligibility != e["eligibility"])
                or assessment.score_max < filters.min_score
                or not current_listing(record.data, filters.posted_days, at)):
            continue
        items.append({**record.data, "vacancy_id": record.id, "search_id": assessment.search_id,
            "resume_id": assessment.resume_id, "category": assessment.category, "pool": assessment.pool,
            "score": assessment.score_min, "score_min": assessment.score_min, "score_max": assessment.score_max,
            "eligibility": e["eligibility"], "explanation": e, "review_reason": reason})
    return items


def combined_results(db: Session, offset: int, limit: int, review: bool | None) -> dict[str, Any]:
    at = now()
    records = db.scalar(select(Candidate.facts["resumes"]).where(Candidate.id == 1)) or {}
    retired = {rid for rid, record in records.items() if record.get("search_retired")}
    query = select(SavedSearch.id, SavedSearch.resume_id, SavedSearch.filters, SavedSearch.results).where(
        SavedSearch.status.in_(["complete", "queued", "running", "failed"]), SavedSearch.result_count > 0
    ).order_by(SavedSearch.id)
    snapshot = []
    for row in db.execute(query):
        sid, rid, filters, jobs = row[0], row[1], row[2], row[3]
        if rid in retired:
            continue
        for job in jobs:
            if (job.get("eligibility") == "rejected" or not job.get("explanation", {}).get("recommendable", True)
                    or not current_listing(job, filters.get("posted_days", 0), at)):
                continue
            snapshot.append({**job, "search_id": sid, "resume_id": rid})
    matches, _ = deduplicate_results(snapshot)
    if matches:
        matches = apply_decisions(db, matches)
    matched_ids = {item.get("vacancy_id") for item in matches}
    questions, _ = deduplicate_results([row for row in manual_candidates(db, at, retired) if row["vacancy_id"] not in matched_ids])
    if questions:
        questions = apply_decisions(db, questions)
    if review is None:
        review = not matches and bool(questions)
    items = questions if review else matches
    items.sort(key=ranking_key)
    return {"items": items[offset:offset + limit], "total": len(items),
            "matched": len(matches), "review": len(questions), "showing_review": review}
