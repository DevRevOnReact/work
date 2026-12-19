from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from .accounts import WebSession, require_owner, router as accounts_router
from .workspaces import upgrade_members
from .company_api import router as company_router
from .config import settings
from .db import SessionLocal, session
from .history_api import router as history_router
from .http import authenticate, serialize as serialize
from .job_api import router as job_router
from .vacancy_import_api import router as vacancy_import_router
from .linkedin_api import router as linkedin_router
from .linkedin_jobs import router as linkedin_jobs_router
from .profile_api import router as profile_router
from .developer_chat import router as developer_router
from .development_agent import router as agent_router
from .reply_api import mini as reply_mini, web as reply_web
from .reply_runtime import ReplyWorker
from .mobile_api import admin as mobile_admin, mobile
from .resume_api import router as resume_router
from .search_api import router as search_router
from .services import (
    bootstrap,
)
from .source_api import router as source_router
from .notifications import router as notification_router
from .top_vacancies import router as top_router
from .automation_api import router as automation_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if settings().hosted_mode and not settings().auth_required:
        raise RuntimeError("Hosted mode requires AUTH_REQUIRED=true")
    if settings().auth_required and len(settings().api_token.get_secret_value()) < 32:
        raise RuntimeError("API_TOKEN must be at least 32 characters")
    settings().data_dir.mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        from .resumes import refresh_resume_records
        refresh_resume_records(db)
        bootstrap(db)
        from .companies import seed_companies
        from .search_setup import ensure_discovery_sources, ensure_resume_searches
        ensure_resume_searches(db)
        ensure_discovery_sources(db)
        seed_companies(db)
        db.commit()
    upgrade_members()
    from .search_runtime import SearchRuntime
    runtime = SearchRuntime() if settings().embedded_searches else None
    app.state.search_runtime = runtime
    if runtime:
        runtime.start()
    from .application_runtime import ApplicationRuntime
    application_runtime = ApplicationRuntime()
    app.state.application_runtime = application_runtime
    application_runtime.start()
    assistant = ReplyWorker() if settings().assistant_model_url else None
    if assistant:
        assistant.thread.start()
    try:
        yield
    finally:
        if assistant:
            assistant.stop()
        if runtime:
            runtime.stop()
        application_runtime.stop()


app = FastAPI(title="JobPilot", version="0.1.0", lifespan=lifespan)
app.add_middleware(WebSession)
app.include_router(accounts_router)


@app.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def ready(db: Session = Depends(session)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
        if not settings().embedded_searches:
            from redis import Redis
            Redis.from_url(settings().redis_url, socket_connect_timeout=2, socket_timeout=2).ping()
    except Exception as exc:
        raise HTTPException(503, "Dependency unavailable") from exc
    return {"status": "ready"}


app.include_router(profile_router)
app.include_router(reply_web)
app.include_router(developer_router, dependencies=[Depends(require_owner)])
app.include_router(agent_router, dependencies=[Depends(require_owner)])
app.include_router(mobile_admin, dependencies=[Depends(require_owner)])
app.include_router(mobile, dependencies=[Depends(require_owner)])
app.include_router(reply_mini, dependencies=[Depends(require_owner)])
app.include_router(resume_router)
app.include_router(source_router)
app.include_router(job_router)
app.include_router(vacancy_import_router)
app.include_router(history_router)
app.include_router(search_router)
from .assessment_api import router as assessment_router
app.include_router(assessment_router)
app.include_router(linkedin_router)
app.include_router(linkedin_jobs_router)
app.include_router(company_router)
app.include_router(notification_router)
app.include_router(top_router)
from .telegram_mini import router as telegram_mini_router
app.include_router(telegram_mini_router, dependencies=[Depends(require_owner)])
app.include_router(automation_router)


@app.get("/release", dependencies=[Depends(authenticate)])
def release() -> dict[str, str | int]:
    import os
    from .matching import SCORING_VERSION
    from .top_vacancies import WINDOW_HOURS, MIN_SCORE
    return {"commit": os.environ.get("RENDER_GIT_COMMIT", "local"), "top_window_hours": WINDOW_HOURS,
            "top_min_score": MIN_SCORE, "scoring_version": SCORING_VERSION}
