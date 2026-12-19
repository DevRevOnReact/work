from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .config import settings
from .db import session
from .http import authenticate, serialize
from .models import Audit, Candidate, Resume, SavedSearch, SearchNotification, TopVacancy, now
from .progress import advance
from .schedule import next_run
from .search_setup import ensure_resume_searches
from .searches import SearchInput, search_profile

router = APIRouter(dependencies=[Depends(authenticate)])


def validate(db: Session, body: SearchInput) -> None:
    if not body.name.strip():
        raise HTTPException(422, "Укажите название поиска")
    try:
        search_profile(db, body.resume_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/searches")
def list_searches(db: Session = Depends(session)) -> list[dict[str, Any]]:
    # Recover the visible state after a killed worker; the hard task limit is 10 minutes.
    stale = list(db.scalars(select(SavedSearch.id).where(
        SavedSearch.status == "running", SavedSearch.started_at < now() - timedelta(minutes=20))))
    if stale:
        db.execute(update(SavedSearch).where(
            SavedSearch.id.in_(stale), SavedSearch.status == "running",
            SavedSearch.started_at < now() - timedelta(minutes=20),
        ).values(status="failed", completed_at=now(), errors=["Поиск прерван; запустите его снова"],
                 progress=advance({}, "failed", "Поиск прерван: превышено время выполнения", "error")))
        db.commit()
    # Summary polling must not repeatedly transfer up to 500 full descriptions per CV.
    columns = [column for column in SavedSearch.__table__.columns if column.name != "results"]
    schedule_offset = 17 if settings().hosted_mode and not settings().automatic_search_schedule else 0
    return [{**dict(row), "next_run_at": next_run(row["started_at"], schedule_offset) if row["enabled"] else None,
             "schedule_timezone": settings().search_timezone}
            for row in db.execute(select(*columns).where(SavedSearch.status != "archived").order_by(SavedSearch.name)).mappings()]


@router.post("/searches/setup")
def setup_searches(db: Session = Depends(session)) -> dict[str, int]:
    created = ensure_resume_searches(db)
    db.commit()
    return {"created": created}


@router.get("/searches/combined")
def combined_searches(review: bool | None = None, offset: int = Query(default=0, ge=0),
                      limit: int = Query(default=20, ge=1, le=50),
                      db: Session = Depends(session)) -> dict[str, Any]:
    from .search_results import combined_results
    return combined_results(db, offset, limit, review)


@router.get("/searches/{search_id}")
def search_detail(search_id: str, db: Session = Depends(session)) -> dict[str, Any]:
    search = db.get(SavedSearch, search_id)
    if not search:
        raise HTTPException(404, "Поиск не найден")
    return serialize(search)


@router.get("/searches/{search_id}/runs")
def search_runs(search_id: str, db: Session = Depends(session)) -> list[dict[str, Any]]:
    if db.get(SavedSearch, search_id) is None:
        raise HTTPException(404, "Поиск не найден")
    rows = db.scalars(select(Audit).where(
        Audit.kind.in_(["search_completed", "search_failed"]),
        Audit.detail["search_id"].as_string() == search_id,
    ).order_by(Audit.id.desc()).limit(30))
    return [{"status": row.kind, "recorded_at": row.created_at, **row.detail} for row in rows]


@router.post("/searches")
def create_search(body: SearchInput, db: Session = Depends(session)) -> dict[str, Any]:
    validate(db, body)
    s = SavedSearch(name=body.name.strip(), resume_id=body.resume_id,
                    filters=body.filters.model_dump(), enabled=body.enabled)
    db.add(s)
    db.commit()
    return serialize(s)


@router.put("/searches/{search_id}")
def update_search(search_id: str, body: SearchInput, db: Session = Depends(session)) -> dict[str, Any]:
    s = db.get(SavedSearch, search_id)
    if not s:
        raise HTTPException(404, "Поиск не найден")
    if s.status in {"queued", "running", "archived"}:
        raise HTTPException(409, "Дождитесь завершения поиска")
    validate(db, body)
    changed = s.resume_id != body.resume_id or s.filters != body.filters.model_dump()
    s.name, s.resume_id, s.filters, s.enabled = body.name.strip(), body.resume_id, body.filters.model_dump(), body.enabled
    if changed:
        s.results, s.result_count, s.completed_at, s.errors, s.status = [], 0, None, [], "idle"
        s.progress = {}
        db.execute(delete(TopVacancy).where(TopVacancy.search_id == s.id, TopVacancy.favorite.is_(False)))
    db.commit()
    return serialize(s)


@router.delete("/searches/{search_id}")
def delete_search(search_id: str, db: Session = Depends(session)) -> dict[str, bool]:
    s = db.get(SavedSearch, search_id)
    if not s:
        raise HTTPException(404, "Поиск не найден")
    if s.status in {"queued", "running"}:
        raise HTTPException(409, "Дождитесь завершения поиска")
    archive_search(db, s)
    db.commit()
    return {"deleted": True, "archived": True}


def archive_search(db: Session, s: SavedSearch) -> None:
    search_id = s.id
    # Preserve assessment/outcome foreign keys and delivery history after removing a search from the UI.
    s.enabled, s.status = False, "archived"
    db.execute(update(SearchNotification).where(SearchNotification.search_id == search_id,
        SearchNotification.status == "pending").values(status="superseded"))
    db.execute(delete(TopVacancy).where(TopVacancy.search_id == search_id, TopVacancy.favorite.is_(False)))


@router.post("/searches/{search_id}/run")
def run_search(search_id: str, request: Request, db: Session = Depends(session)) -> dict[str, bool]:
    s = db.get(SavedSearch, search_id)
    if not s:
        raise HTTPException(404, "Поиск не найден")
    if s.status in {"queued", "running", "archived"}:
        raise HTTPException(409, "Поиск уже выполняется")
    if settings().embedded_searches:
        runtime = getattr(request.app.state, "search_runtime", None)
        if runtime is None:
            raise HTTPException(503, "Локальный планировщик ещё не запущен")
        if not runtime.enqueue(search_id):
            raise HTTPException(409, "Поиск уже в очереди")
        return {"queued": True}
    # Claim before publishing so duplicate requests cannot enqueue the same search.
    claimed = db.execute(update(SavedSearch).where(
        SavedSearch.id == search_id, SavedSearch.status.notin_(["queued", "running"]),
    ).values(status="queued", started_at=now(), completed_at=None, errors=[],
             progress=advance({}, "queued", "В очереди фонового обработчика"))
      .returning(SavedSearch.id)).scalar_one_or_none()
    db.commit()
    if not claimed:
        raise HTTPException(409, "Поиск уже в очереди")
    from .workers import run_saved_search
    try:
        run_saved_search.delay(search_id)
    except Exception as exc:
        db.execute(update(SavedSearch).where(SavedSearch.id == search_id).values(
            status="failed", completed_at=now(), errors=["Очередь недоступна"],
            progress=advance({}, "failed", "Очередь недоступна", "error")))
        db.commit()
        raise HTTPException(503, "Очередь недоступна; проверьте Redis и worker") from exc
    return {"queued": True}



@router.post("/searches/run-all")
def run_all_searches(request: Request, db: Session = Depends(session)) -> dict[str, Any]:
    """Run every current profile once, including manual-only searches."""
    created = ensure_resume_searches(db, manual=True)
    candidate = db.get(Candidate, 1)
    records = candidate.facts.get("resumes", {}) if candidate else {}
    resumes = {rid: name for rid, name in db.execute(select(Resume.id, Resume.filename).where(Resume.storage_key != ""))
               if not records.get(rid, {}).get("search_retired")}
    eligible = {rid for rid in resumes if records.get(rid, {}).get("text")}
    rows = list(db.execute(select(SavedSearch.id, SavedSearch.resume_id, SavedSearch.status)
                           .where(SavedSearch.resume_id.in_(eligible), SavedSearch.status != "archived")))
    if not rows:
        raise HTTPException(422, "Нет доступных резюме для поиска. Загрузите резюме с текстом.")
    db.commit()
    queued, busy, failed = 0, 0, 0
    covered: set[str] = set()
    for sid, rid, status in rows:
        if status in {"queued", "running"}:
            busy += 1
        else:
            try:
                run_search(sid, request, db)
                queued += 1
            except HTTPException as error:
                if error.status_code == 409:
                    busy += 1
                elif error.status_code in (404, 503):
                    failed += 1
                    continue
                else:
                    raise
        covered.add(rid)
    return {"queued": queued, "busy": busy, "failed": failed, "created": created,
            "covered": len(covered), "total": len(resumes),
            "skipped": [name for rid, name in resumes.items() if rid not in covered]}
