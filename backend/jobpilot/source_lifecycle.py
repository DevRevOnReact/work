"""Retain listings removed from a complete authoritative feed as closed observations."""
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session
from .domain import JobInput
from .models import Source, VacancyRecord, now
from .top_vacancies import publication


def missing_listings(db: Session, sources: list[Source], jobs: list[JobInput], diagnostics: dict[str, Any]) -> list[JobInput]:
    boards = {(s.provider, s.board): diagnostics[s.id] for s in sources if s.provider in {"greenhouse", "ashby", "lever"}
              and s.id in diagnostics and diagnostics[s.id].get("complete") and not diagnostics[s.id].get("error")}
    if not boards:
        return []
    present = {(job.provider, job.external_id) for job in jobs}
    query = select(VacancyRecord.data).where(VacancyRecord.data["provider"].as_string().in_(sorted({p for p, _ in boards})))
    output = []
    data: dict[str, Any]
    for data in db.scalars(query.execution_options(yield_per=200)):
        external = str(data.get("external_id", ""))
        board = external.split(":", 1)[0]
        diagnostic = boards.get((data.get("provider"), board))
        if diagnostic is None or (data.get("provider"), external) in present:
            continue
        checked = publication(diagnostic.get("checked_at")) or now()
        output.append(JobInput.model_validate(data).model_copy(update={
            "verification_status": "not_listed_in_primary_feed", "verified_at": checked}))
    return output
