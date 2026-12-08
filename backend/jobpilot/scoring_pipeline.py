"""Bounded-memory assessment of complete feeds. No notifications are sent here."""
from datetime import datetime
from typing import Any, Callable
from sqlalchemy.orm import Session
from .domain import JobInput
from .models import SavedSearch
from .score_rules import ranking_key
from .searches import SearchFilters, make_results
from .top_vacancies import qualifies, save_top_vacancies
from .vacancy_identity import deduplicate_results
from .vacancy_review import prepare_reviews

BATCH_SIZE = 200
SNAPSHOT_LIMIT = 500


def score_batches(db: Session, search: SavedSearch, jobs: list[JobInput], *, at: datetime,
                  window_days: int, progress: Callable[[int, int], None] | None = None,
                  notifications_allowed: bool = True, enqueue_without_credentials: bool = False) -> dict[str, Any]:
    raw, duplicates = deduplicate_results([job.model_dump(mode="json") for job in jobs])
    keeper: list[dict[str, Any]] = []
    himalayas: list[dict[str, Any]] = []
    selection: dict[str, int] = {"duplicates": duplicates}
    count = top_count = review_count = 0
    filters = SearchFilters.model_validate(search.filters)
    for offset in range(0, len(raw), BATCH_SIZE):
        inputs = [JobInput.model_validate(value) for value in raw[offset:offset + BATCH_SIZE]]
        results, matched = make_results(db, search, inputs, at=at, persist=True, window_days=window_days,
                                        diagnostics=selection, limit=None)
        count += matched
        for result in results:
            result["notification_eligible"] = notifications_allowed
        top = [job for job in results if qualifies(job, at)]
        if notifications_allowed:
            top = prepare_reviews(db, search, top, queue=False, enqueue_without_credentials=enqueue_without_credentials)
        top_count += len(top)
        review_count += sum(row.get("eligibility") == "unknown" and row.get("review_status") != "approved" for row in top)
        save_top_vacancies(db, search, top)
        keeper.extend(results)
        if filters.sort == "newest":
            keeper.sort(key=lambda row: (row.get("published_at") or "", row["score"]), reverse=True)
        elif filters.sort == "company":
            keeper.sort(key=lambda row: (row["company"].casefold(), -row["score"], row["canonical_url"]))
        else:
            keeper.sort(key=ranking_key)
        del keeper[SNAPSHOT_LIMIT:]
        himalayas.extend(row for row in results if row["provider"] == "himalayas" and row.get("score_min", 0) >= 70
                          and row["explanation"].get("potential_match", True) and row.get("category") in {"priority", "promising", "clarify"})
        himalayas.sort(key=ranking_key)
        del himalayas[12:]
        db.commit()
        if progress:
            progress(min(len(raw), offset + BATCH_SIZE), len(raw))
    return {"results": keeper, "count": count, "himalayas": himalayas, "selection": selection,
            "unique_vacancies": len(raw), "duplicates": duplicates, "top_count": top_count, "review_count": review_count}
