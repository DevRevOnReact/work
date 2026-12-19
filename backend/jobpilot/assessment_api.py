"""Authenticated evidence browser, re-evaluation and minimal outcome tracking."""
from contextvars import copy_context
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, sessionmaker

from .db import session
from .domain import JobInput
from .http import authenticate, serialize
from .models import (
    Application,
    Audit,
    Candidate,
    Job,
    RecruitmentOutcome,
    SavedSearch,
    SearchAssessment,
    VacancyRecord,
    now,
)
from .search_policy import SearchPolicy, policy_for

router = APIRouter(dependencies=[Depends(authenticate)])


@router.get("/search-policy")
def get_policy(db: Session = Depends(session)) -> dict[str, Any]:
    candidate = db.get(Candidate, 1)
    return policy_for(candidate.facts if candidate else {}).model_dump()


@router.put("/search-policy")
def put_policy(body: SearchPolicy, db: Session = Depends(session)) -> dict[str, Any]:
    candidate = db.get(Candidate, 1)
    if candidate is None:
        raise HTTPException(409, "Candidate profile missing")
    candidate.facts = {**candidate.facts, "search_policy": body.model_dump()}
    from .search_setup import ensure_resume_searches
    ensure_resume_searches(db)
    for search in db.scalars(select(SavedSearch)):
        if search.name == "Python backend · смежное направление" and search.status != "archived":
            search.enabled = body.adjacent_backend_enabled
    db.add(Audit(kind="search_policy_updated", detail=body.model_dump()))
    db.commit()
    return body.model_dump()


@router.get("/searches/{search_id}/assessments")
def list_assessments(search_id: str,
                     category: Literal["", "priority", "promising", "clarify", "low", "excluded"] = "",
                     pool: Literal["", "active", "unknown_date", "reserve"] = "",
                     offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=100),
                     db: Session = Depends(session)) -> dict[str, Any]:
    if db.get(SavedSearch, search_id) is None:
        raise HTTPException(404, "Search missing")
    query = select(SearchAssessment, VacancyRecord).join(VacancyRecord).where(SearchAssessment.search_id == search_id)
    if category:
        query = query.where(SearchAssessment.category == category)
    if pool:
        query = query.where(SearchAssessment.pool == pool)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    from .score_rules import CATEGORY_ORDER, CRITERIA
    order = case(CATEGORY_ORDER, value=SearchAssessment.category, else_=5)
    rows = db.execute(query.order_by(order, SearchAssessment.score_min.desc(),
                      *(SearchAssessment.explanation["criteria"][i]["score_min"].as_integer().desc() for i in range(len(CRITERIA))),
                      SearchAssessment.evaluated_at.desc(), VacancyRecord.id)
                      .offset(offset).limit(limit))
    return {"total": total, "items": [{**record.data, "vacancy_id": record.id, "search_id": a.search_id,
        "resume_id": a.resume_id, "category": a.category, "pool": a.pool, "score": a.score_min,
        "score_min": a.score_min, "score_max": a.score_max, "explanation": a.explanation,
        "discovered_at": record.first_seen, "last_seen_at": record.last_seen, "evaluated_at": a.evaluated_at,
        "eligibility": a.explanation.get("eligibility", "unknown")} for a, record in rows]}


@router.post("/searches/{search_id}/reevaluate")
def reevaluate(search_id: str, request: Request, response: Response, background_tasks: BackgroundTasks,
               db: Session = Depends(session)) -> dict[str, Any]:
    search = db.get(SavedSearch, search_id)
    if search is None:
        raise HTTPException(404, "Search missing")
    if search.status in {"running", "queued", "archived"}:
        raise HTTPException(409, "Search is already running")
    count = db.scalar(select(func.count()).select_from(SearchAssessment).where(SearchAssessment.search_id == search_id)) or 0
    if count > 500:
        from sqlalchemy import update

        from .progress import advance
        claimed = db.execute(update(SavedSearch).where(SavedSearch.id == search_id,
            SavedSearch.status.notin_(["queued", "running"])).values(status="queued", started_at=now(),
            progress={**advance({}, "queued", "Переоценка сохранённых вакансий в очереди"), "operation": "reevaluate"})
            .returning(SavedSearch.id)).scalar_one_or_none()
        db.commit()
        if not claimed:
            raise HTTPException(409, "Search is already running")
        factory = sessionmaker(db.get_bind(), expire_on_commit=False)
        runtime = getattr(request.app.state, "search_runtime", None)
        if runtime:
            runtime.executor.submit(copy_context().run, reevaluate_background, search_id, factory)
        else:
            background_tasks.add_task(reevaluate_background, search_id, factory)
        response.status_code = 202
        return {"status": "queued", "total": count, "external_actions": 0}
    return replay_stored(db, search)


def replay_stored(db: Session, search: SavedSearch) -> dict[str, Any]:
    search_id = search.id
    rows = db.scalars(select(VacancyRecord).join(SearchAssessment).where(SearchAssessment.search_id == search_id))
    jobs = [JobInput.model_validate(row.data) for row in rows]
    candidate = db.get(Candidate, 1)
    from .progress import advance
    from .scoring_pipeline import score_batches
    def progress(done: int, total: int) -> None:
        search.progress = {**advance(search.progress, "scoring", f"Переоценено {done} из {total}", done=done, total=total), "operation": "reevaluate"}
    batch = score_batches(db, search, jobs, at=now(), notifications_allowed=False, progress=progress,
                          window_days=policy_for(candidate.facts if candidate else {}).repeat_days)
    diagnostics, count = batch["selection"], batch["count"]
    search.results, search.result_count = batch["results"], count
    db.add(Audit(kind="search_reevaluated", detail={"search_id": search_id, "selection": diagnostics, "external_actions": 0}))
    db.commit()
    return {"evaluated": len(jobs), "results": count, "selection": diagnostics}


def reevaluate_background(search_id: str, factory: Any) -> None:
    with factory() as db:
        search = db.get(SavedSearch, search_id)
        if not search or search.status != "queued":
            return
        try:
            search.status = "running"; db.commit()
            replay_stored(db, search)
            search.status, search.completed_at = "complete", now()
            from .progress import advance
            search.progress = {**advance(search.progress, "complete", "Переоценка завершена; внешних действий нет"), "operation": "reevaluate"}
            db.commit()
        except Exception:
            db.rollback()
            search = db.get(SavedSearch, search_id)
            if search:
                search.status, search.errors = "failed", ["Переоценка прервана; сохранённая история доступна"]
                db.commit()


@router.get("/vacancy-records/{vacancy_id}/history")
def vacancy_history(vacancy_id: str, db: Session = Depends(session)) -> list[dict[str, Any]]:
    return [serialize(row) for row in db.scalars(select(Audit).where(Audit.kind == "vacancy_updated",
        Audit.detail["vacancy_id"].as_string() == vacancy_id).order_by(Audit.id.desc()).limit(50))]


class OutcomeInput(BaseModel):
    vacancy_id: str = Field(max_length=64)
    search_id: str = Field(max_length=36)
    application_id: str | None = Field(default=None, max_length=36)
    status: Literal["applied", "recruiter_reply", "interview", "rejected", "offer"]
    note: str = Field(default="", max_length=2000)


@router.post("/recruitment-outcomes")
def record_outcome(body: OutcomeInput, db: Session = Depends(session)) -> dict[str, Any]:
    a = db.get(SearchAssessment, (body.search_id, body.vacancy_id))
    if a is None:
        raise HTTPException(404, "Assessment missing")
    if body.application_id:
        app = db.get(Application, body.application_id)
        record = db.get(VacancyRecord, body.vacancy_id)
        job = db.get(Job, app.job_id) if app else None
        from .vacancy_identity import canonical_url
        if not job or not record or canonical_url(job.canonical_url) != canonical_url(record.data["canonical_url"]):
            raise HTTPException(422, "Application must belong to this vacancy")
    row = RecruitmentOutcome(**body.model_dump(), resume_id=a.resume_id,
        scoring_version=a.explanation.get("scoring_version", "unknown"), assessment=a.explanation)
    db.add(row)
    db.commit()
    return serialize(row)


@router.get("/recruitment-outcomes")
def outcomes(db: Session = Depends(session)) -> list[dict[str, Any]]:
    return [serialize(row) for row in db.scalars(select(RecruitmentOutcome).order_by(RecruitmentOutcome.created_at.desc()).limit(200))]
