"""Content-addressed, validated case reuse; cached text is never candidate evidence."""
import hashlib
import json
from datetime import timedelta
from threading import RLock

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import settings
from .cv_concepts import VERSION, ProjectBatch, ProjectConcept, suggest_projects
from .domain import JobInput, Profile
from .models import CVCaseCache, now

_generation = RLock()


def case_key(profile: Profile, vacancy: JobInput) -> str:
    inputs = [VERSION, settings().cv_model_name or settings().assistant_model_name, settings().assistant_model_url,
              profile.model_dump(mode="json"), vacancy.model_dump(mode="json", include={"title", "company", "description"})]
    return hashlib.sha256(json.dumps(inputs, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def cached(db: Session, key: str) -> CVCaseCache | None:
    return db.scalar(select(CVCaseCache).where(CVCaseCache.key == key, CVCaseCache.expires_at > now())
                     .execution_options(populate_existing=True))


def reusable(db: Session, key: str) -> tuple[list[ProjectConcept], str, bool] | None:
    row = cached(db, key)
    if row:
        try:
            cases = ProjectBatch.model_validate({"projects": row.projects}).projects if row.projects else []
            return cases, row.note, bool(cases)
        except ValueError:
            pass
    return None


def projects_for(db: Session, profile: Profile, vacancy: JobInput, *, refresh: bool = False) -> tuple[list[ProjectConcept], str, bool]:
    key = case_key(profile, vacancy)
    result = None if refresh else reusable(db, key)
    if result is not None:
        return result
    with _generation:
        result = None if refresh else reusable(db, key)
        if result is not None:
            return result
        cases, note = suggest_projects(profile, vacancy)
        # Only model-validated output enters this cache, never client-supplied cases.
        db.execute(delete(CVCaseCache).where(CVCaseCache.expires_at <= now(), CVCaseCache.key != key)
                   .execution_options(synchronize_session=False))
        db.merge(CVCaseCache(key=key, projects=[case.model_dump() for case in cases], note=note,
                            expires_at=now() + (timedelta(days=1) if cases else timedelta(minutes=2))))
        db.commit()
        return cases, note, False


