"""Durable evidence. Discovery time never becomes publication time."""
import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .domain import JobInput
from .models import Audit, SavedSearch, SearchAssessment, TopVacancy, VacancyRecord, now
from .vacancy_identity import canonical_url, identity


def record_id(value: str | JobInput | dict[str, Any]) -> str:
    if isinstance(value, str):
        return hashlib.sha256(canonical_url(value).encode()).hexdigest()
    data = value.model_dump(mode="json") if isinstance(value, JobInput) else value
    if data.get("provider") in {"greenhouse", "ashby", "lever", "linkedin"} and data.get("external_id"):
        return identity(data)
    return record_id(data.get("canonical_url", ""))


def save_assessments(db: Session, search: SavedSearch, rows: list[tuple[JobInput, dict[str, Any], str]],
                     at: datetime | None = None) -> None:
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    stamp = at or now()
    unique = {record_id(job): (job, result, pool) for job, result, pool in rows}
    previous = {}
    ids = list(unique)
    for start in range(0, len(ids), 300):
        previous.update({row.id: row for row in db.scalars(select(VacancyRecord).where(VacancyRecord.id.in_(ids[start:start + 300]))
                                                          .execution_options(populate_existing=True))})
    records, assessments = [], []
    meaningful = ("title", "company", "location", "description", "salary", "expires_at", "remote_countries", "remote_timezone_offsets", "application_url", "canonical_url")
    def lifecycle(data: dict[str, Any]) -> str:
        return "closed" if data.get("verification_status") in {"closed", "not_listed_in_primary_feed"} else "listed"
    for key, (job, result, pool) in unique.items():
        data = job.model_dump(mode="json")
        snapshot = {field: data.get(field) for field in meaningful}
        snapshot["lifecycle_state"] = lifecycle(data)
        digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
        result["source_revision"] = digest
        old = previous.get(key)
        if old and old.content_hash != digest:
            result["source_update"] = digest
            data["_meaningful_revision"] = digest
            changes = {field: {"before": old.data.get(field), "after": data.get(field)} for field in meaningful if old.data.get(field) != data.get(field)}
            if lifecycle(old.data) != lifecycle(data):
                changes["lifecycle_state"] = {"before": lifecycle(old.data), "after": lifecycle(data)}
            db.add(Audit(kind="vacancy_updated", detail={"vacancy_id": key, "changes": changes}))
        elif old and old.data.get("_meaningful_revision") == digest:
            # A later resume in the same cycle must retain the shared source update.
            data["_meaningful_revision"] = digest
            result["source_update"] = digest
        records.append({"id": key, "data": data, "content_hash": digest,
                        "first_seen": old.first_seen if old else job.discovered_at or stamp, "last_seen": stamp})
        assessments.append({"search_id": search.id, "vacancy_id": key, "resume_id": search.resume_id,
                            "category": result.get("category", "excluded"), "pool": pool,
                            "score_min": result.get("score_min", result.get("score", 0)),
                            "score_max": result.get("score_max", result.get("score", 0)),
                            "explanation": result, "evaluated_at": stamp})
    # Refresh existing cards even when the new assessment no longer qualifies for top.
    top_ids = [hashlib.sha256(f"{search.resume_id}:{key}".encode()).hexdigest() for key in unique]
    for top in db.scalars(select(TopVacancy).where(TopVacancy.id.in_(top_ids))):
        observation = unique.get(record_id(top.data))
        if observation:
            source, explanation, pool = observation
            top.data = {**top.data, **source.model_dump(mode="json"), "score": explanation.get("score_min", 0),
                "score_min": explanation.get("score_min", 0), "score_max": explanation.get("score_max", 0),
                "category": explanation.get("category"), "pool": pool, "explanation": explanation,
                "eligibility": explanation.get("eligibility", "rejected")}
            top.score = explanation.get("score_min", 0)
    for start in range(0, len(records), 50):
        stmt = insert(VacancyRecord).values(records[start:start + 50])
        db.execute(stmt.on_conflict_do_update(index_elements=[VacancyRecord.id], set_={
            key: getattr(stmt.excluded, key) for key in ("data", "content_hash", "last_seen")}))
        assessment_stmt = insert(SearchAssessment).values(assessments[start:start + 50])
        db.execute(assessment_stmt.on_conflict_do_update(index_elements=[SearchAssessment.search_id, SearchAssessment.vacancy_id],
            set_={key: getattr(assessment_stmt.excluded, key) for key in ("resume_id", "category", "pool", "score_min", "score_max", "explanation", "evaluated_at")}))
