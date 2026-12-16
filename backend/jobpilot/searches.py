"""Independent saved searches over public employer feeds."""
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .domain import SKILL_ALIASES, JobInput, Profile, evaluate
from .models import Candidate, Resume, SavedSearch
from .workplace import classify


class SearchFilters(BaseModel):
    direction: Literal["", "frontend", "fullstack", "applied_ai", "backend"] = ""
    title: str = Field(default="", max_length=200)
    keywords: str = Field(default="", max_length=300)
    exclude: str = Field(default="", max_length=300)
    skills: str = Field(default="", max_length=300)
    skills_mode: Literal["all", "any"] = "all"
    keywords_mode: Literal["all", "any"] = "all"
    sort: Literal["score", "newest", "company"] = "score"
    company: str = Field(default="", max_length=200)
    salary_text: str = Field(default="", max_length=200)
    employment_type: str = Field(default="", max_length=100)
    seniority: str = Field(default="", max_length=100)
    location: str = Field(default="", max_length=200)
    work_mode: Literal["", "remote", "hybrid", "onsite"] = ""
    salary: Literal["", "yes", "no"] = ""
    provider: Literal["", "greenhouse", "ashby", "lever", "remotive", "arbeitnow", "himalayas", "linkedin"] = ""
    eligibility: Literal["", "eligible", "unknown", "rejected"] = ""
    min_score: int = Field(default=0, ge=0, le=100)
    posted_days: int = Field(default=0, ge=0, le=3650)


class SearchInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    resume_id: str
    filters: SearchFilters = Field(default_factory=SearchFilters)
    enabled: bool = True


def search_profile(db: Session, resume_id: str) -> Profile:
    candidate = db.get(Candidate, 1)
    resume = db.get(Resume, resume_id)
    if not candidate or not resume:
        raise ValueError("Резюме не найдено")
    record = candidate.facts.get("resumes", {}).get(resume_id)
    if not record or not record.get("text"):
        raise ValueError("Текст резюме недоступен; загрузите файл повторно")
    # Keep separately entered location and authorization, but use only the chosen
    # document's extracted experience and skills, never the active document's.
    from .resumes import verified_resume
    parsed = verified_resume(db, resume, candidate.facts.get("resumes", {}))
    parsed_facts = parsed.facts
    facts = {**candidate.facts, **parsed_facts,
             "location": candidate.facts.get("location", "") or parsed_facts.get("location", ""),
             "active_resume_id": resume_id,
             "resume_text": parsed.text, "resume_filename": resume.filename,
             "resume_parse_warnings": parsed.warnings,
             "search_locations": candidate.facts.get("search_locations", [])}
    from .candidate_evidence import extract_evidence
    facts["evidence"] = extract_evidence(parsed.text, resume.filename)
    return Profile.model_validate(facts)


def phrases(value: str) -> list[str]:
    return [part.strip().casefold() for part in value.split(",") if part.strip()]


def skill_present(skill: str, text: str) -> bool:
    aliases = next((aliases for name, aliases in SKILL_ALIASES.items() if name.casefold() == skill.casefold()), (skill,))
    return any(re.search(r"(?<![\w+#])" + re.escape(alias) + r"(?![\w+#])", text, re.I) for alias in aliases)


def work_mode(job: JobInput) -> str:
    return classify(job.location, job.description, job.title)


def matches_title(title: str, requested: str) -> bool:
    from .title_match import normalized_title
    terms = phrases(requested)
    if not terms:
        return True
    normalized = normalized_title(title)
    return any(re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", value)
               for term in terms for phrase, value in ((term, title.casefold()), (normalized_title(term), normalized)))


def matches(job: JobInput, filters: SearchFilters, result: dict[str, Any] | None = None, *,
            at: datetime | None = None) -> bool:
    title = job.title.casefold()
    text = (job.title + " " + job.description).casefold()
    location = job.location.casefold()
    if not matches_title(title, filters.title):
        return False
    words = filters.keywords.casefold().replace(",", " ").split()
    if words and not (all if filters.keywords_mode == "all" else any)(word in text for word in words):
        return False
    if filters.exclude and any(term.strip().casefold() in text for term in filters.exclude.split(",") if term.strip()):
        return False
    skills = phrases(filters.skills)
    if skills and not (all if filters.skills_mode == "all" else any)(skill_present(term, text) for term in skills):
        return False
    if phrases(filters.company) and not any(term in job.company.casefold() for term in phrases(filters.company)):
        return False
    if filters.salary_text and filters.salary_text.strip().casefold() not in (job.salary or "").casefold():
        return False
    if filters.employment_type and filters.employment_type.strip().casefold() not in text:
        return False
    if filters.seniority and filters.seniority.strip().casefold() not in title:
        return False
    if phrases(filters.location) and not any(term in location for term in phrases(filters.location)):
        return False
    if filters.provider and filters.provider != job.provider:
        return False
    if filters.salary and bool(job.salary and job.salary.strip()) != (filters.salary == "yes"):
        return False
    if filters.work_mode:
        if work_mode(job) and work_mode(job) != filters.work_mode:
            return False
    if job.published_at:
        current = at or datetime.now(UTC)
        current = current.replace(tzinfo=UTC) if current.tzinfo is None else current
        published = job.published_at.replace(tzinfo=UTC) if job.published_at.tzinfo is None else job.published_at
        if published > current or (filters.posted_days and published < current - timedelta(days=filters.posted_days)):
            return False
    elif filters.posted_days:
        return False
    return result is None or ((filters.eligibility == "rejected" or
                              (result.get("recommendable", True) and result["eligibility"] != "rejected")) and
                             result.get("score_max", result["score"]) >= filters.min_score and
                             (not filters.eligibility or result["eligibility"] == filters.eligibility))


def manual_review_reason(result: dict[str, Any]) -> str | None:
    """Uncertain leads for the owner only. Never change recommendation eligibility."""
    if (result.get("recommendable") is not False or result.get("eligibility") not in {"eligible", "unknown"}
            or result.get("blockers") or result.get("title_match", {}).get("status") != "matched"):
        return None
    gate = result.get("recommendation_gate", {})
    if gate.get("core_fit") and gate.get("work_access") is False and result["eligibility"] == "unknown":
        return "unconfirmed_access"
    scores = result.get("breakdown", {})
    if (gate.get("work_access") and gate.get("engagement_fit") and gate.get("primary_stack_coverage") == 1
            and not gate.get("unsupported_specialization") and not gate.get("missing_required_stack")
            and result.get("description_quality", {}).get("supported_language")
            and result.get("matched_skills") and not result.get("missing_skills")
            and scores.get("role", 0) >= 7 and scores.get("stack", 0) >= 6
            and scores.get("responsibilities", 0) >= 4):
        tasks: dict[str, Any] = next((c for c in result.get("criteria", []) if c["key"] == "responsibilities"), {})
        if not any(item.get("kind") == "project_task" for item in tasks.get("evidence", [])):
            return "unconfirmed_tasks"
    return None


def published_today(job: JobInput, at: datetime | None = None) -> bool:
    from .config import settings
    if not job.published_at:
        return False
    current = at or datetime.now(UTC)
    published = job.published_at.replace(tzinfo=UTC) if job.published_at.tzinfo is None else job.published_at
    zone = ZoneInfo(settings().search_timezone)
    return published <= current and published.astimezone(zone).date() == current.astimezone(zone).date()


def make_results(db: Session, search: SavedSearch, jobs: list[JobInput], *,
                 today_only: bool = False, at: datetime | None = None, since: datetime | None = None,
                 filters_override: SearchFilters | None = None, limit: int | None = 500,
                 diagnostics: dict[str, int] | None = None, persist: bool = False,
                 window_days: int | None = None, store: bool = True,
                 observations_out: list[tuple[JobInput, dict[str, Any], str]] | None = None) -> tuple[list[dict[str, Any]], int]:
    profile = search_profile(db, search.resume_id)
    from .score_rules import shared_context_hash
    candidate = db.get(Candidate, 1)
    resume = db.get(Resume, search.resume_id)
    shared_hash = shared_context_hash(candidate.facts if candidate else {})
    from .feedback import adjust, preferences
    feedback_rules = preferences(db)
    filters = filters_override or SearchFilters.model_validate(search.filters)
    if filters.direction:
        profile = profile.model_copy(update={"search_direction": filters.direction})
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    observations: list[tuple[JobInput, dict[str, Any], str]] = []
    discovered: dict[str, Any] = {}
    if persist:
        from .models import VacancyRecord
        from .assessment_store import record_id
        from sqlalchemy import select
        ids = [record_id(job) for job in jobs]
        for start in range(0, len(ids), 300):
            discovered.update(dict(db.execute(select(VacancyRecord.id, VacancyRecord.first_seen).where(
                VacancyRecord.id.in_(ids[start:start + 300]))).all()))
    def count_reason(reason: str) -> None:
        if diagnostics is not None:
            diagnostics[reason] = diagnostics.get(reason, 0) + 1
    for job in jobs:
        if persist:
            job = job.model_copy(update={"discovered_at": discovered.get(record_id(job), job.discovered_at or at or datetime.now(UTC))})
        pool = "active"
        current = at or datetime.now(UTC)
        published = job.published_at
        if published and published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        if not published:
            pool = "unknown_date"
        elif window_days and published < current - timedelta(days=window_days):
            pool = "reserve"
        if job.verification_status in {"closed", "not_listed_in_primary_feed"}:
            if persist:
                observations.append((job, {"category": "excluded", "category_reason": "Источник больше не публикует эту вакансию.",
                    "exclusion_kind": "source_closed", "quote": job.canonical_url, "verification_status": job.verification_status,
                    "verified_at": job.verified_at.isoformat() if job.verified_at else None}, pool))
            count_reason("closed")
            continue
        if persist:
            # Preserve every exclusion and its source for later profile re-evaluation.
            relaxed = filters.model_copy(update={"posted_days": 0})
            if not matches(job, relaxed, at=at):
                observations.append((job, {"category": "excluded", "category_reason": "User search filters",
                    "exclusion_kind": "user_filter", "filters": filters.model_dump(), "score_min": 0, "score_max": 0}, pool))
                count_reason("filters")
                continue
        if job.expires_at and job.expires_at <= (at or datetime.now(UTC)):
            if persist:
                observations.append((job, {"category": "excluded", "category_reason": "Source expiry date elapsed", "exclusion_kind": "expired"}, pool))
            count_reason("expired")
            continue
        if since:
            if not job.published_at:
                continue
            published = job.published_at.replace(tzinfo=UTC) if job.published_at.tzinfo is None else job.published_at
            if not since <= published <= (at or datetime.now(UTC)):
                continue
        count_reason("within_window")
        if today_only and not published_today(job, at):
            continue
        if job.canonical_url in seen:
            count_reason("duplicates")
            continue
        seen.add(job.canonical_url)
        if not matches(job, filters.model_copy(update={"posted_days": 0}) if persist else filters, at=at):
            count_reason("filters")
            continue
        result = adjust(job, evaluate(job, profile), feedback_rules)
        from .title_match import match_title
        title_match = match_title(job.title, profile)
        result = {**result, "title_match": title_match,
                  "recommendable": result.get("recommendable", True) and title_match["status"] == "matched"}
        if title_match["status"] != "matched":
            result.update(category="excluded", category_reason=title_match["reason"])
        result = {**result, "shared_context_hash": shared_hash, "resume_sha256": resume.sha256 if resume else None}
        if filters.direction:
            result = {**result, "direction": filters.direction}
        if persist:
            observations.append((job, result, pool))
            count_reason(result.get("category", "promising"))
            if result.get("uncertainties"):
                count_reason("unknown_conditions")
        if matches(job, filters.model_copy(update={"posted_days": 0}) if persist else filters, result, at=at):
            from .assessment_store import record_id
            results.append({**job.model_dump(mode="json"), "vacancy_id": record_id(job),
                            "search_id": search.id, "resume_id": search.resume_id, "score": result["score"],
                            "score_min": result.get("score_min", result["score"]), "score_max": result.get("score_max", result["score"]),
                            "category": result.get("category"), "pool": pool,
                            "eligibility": result["eligibility"], "explanation": result})
        elif title_match["status"] != "matched":
            count_reason("title_" + title_match["status"])
        elif result["eligibility"] == "rejected":
            count_reason("geography")
        elif result.get("score_max", result["score"]) < filters.min_score:
            count_reason("below_score")
        elif filters.eligibility and result["eligibility"] != filters.eligibility:
            count_reason("eligibility_filter")
        else:
            count_reason(manual_review_reason(result) or "qualifications")
    if observations_out is not None:
        observations_out.extend(observations)
    if persist and store:
        from .assessment_store import save_assessments
        save_assessments(db, search, observations, at)
    from .vacancy_identity import deduplicate_results
    results, duplicate_count = deduplicate_results(results)
    if diagnostics is not None:
        diagnostics["duplicates"] = diagnostics.get("duplicates", 0) + duplicate_count
    if filters.sort == "newest":
        results.sort(key=lambda item: (item["published_at"] or "", item["score"]), reverse=True)
    elif filters.sort == "company":
        results.sort(key=lambda item: (item["company"].casefold(), -item["score"], item["canonical_url"]))
    else:
        from .retrieval import rank_candidates
        rank_candidates(results, profile)
    return results[:limit] if limit is not None else results, len(results)
