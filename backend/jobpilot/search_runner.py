"""Bounded feed I/O with short transactions and independently pollable progress."""
import asyncio
from collections import OrderedDict
from datetime import timedelta
from time import monotonic
from urllib.parse import urlsplit
from typing import Any

import httpx
from sqlalchemy import select, update

from .config import workspace_id
from .db import SessionLocal
from .models import SavedSearch, Source, now
from .models import Audit, Candidate
from .search_policy import policy_for
from .progress import advance
from .searches import SearchFilters, make_results, phrases, published_today
from .sources import ADAPTERS
from .sources import HimalayasSource
from .top_vacancies import publication

_cache: OrderedDict[tuple[str, str, str], tuple[float, list[Any]]] = OrderedDict()
_himalayas_details: OrderedDict[str, tuple[float, list[Any]]] = OrderedDict()
_cache_diagnostics: dict[tuple[str, str, str], dict[str, Any]] = {}


def verify_himalayas(jobs: list[dict[str, Any]]) -> tuple[list[Any], list[str]]:
    """Refresh shortlisted listings before putting them into the durable top/outbox."""
    selected = [job for job in jobs if job.get("provider") == "himalayas"]
    if not selected:
        return [], []
    output, errors = [], []
    last_request = 0.0
    deadline, requests = monotonic() + 60, 0
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        for job in selected:
            url = job["canonical_url"]
            cached = _himalayas_details.get(url)
            if cached and monotonic() - cached[0] < 900:
                output.extend(cached[1])
                continue
            if monotonic() >= deadline - 6 or requests >= 8:
                from .domain import JobInput
                output.append(JobInput.model_validate(job).model_copy(update={"verification_status": "verification_budget"}))
                if "Himalayas: достигнут бюджет проверки карточек" not in errors:
                    errors.append("Himalayas: достигнут бюджет проверки карточек")
                continue
            try:
                parsed = urlsplit(url)
                if parsed.scheme != "https" or parsed.hostname != "himalayas.app" or not parsed.path.startswith("/companies/"):
                    raise ValueError("invalid listing URL")
                from time import sleep
                sleep(max(0, 6 - (monotonic() - last_request)))
                requests += 1
                response = client.get("https://himalayas.app/jobs/api" + parsed.path, timeout=max(1, min(20, deadline - monotonic())))
                last_request = monotonic()
                if response.status_code in {404, 410}:
                    from .domain import JobInput
                    fresh = [JobInput.model_validate(job).model_copy(update={"expires_at": now(), "verified_at": now(), "verification_status": "closed"})]
                else:
                    response.raise_for_status()
                    raw = response.json()["job"]
                    if raw["guid"] != url:
                        raise ValueError("listing identity mismatch")
                    fresh = [item.model_copy(update={"verified_at": now(), "verification_status": "source_confirmed",
                                                    "discovered_at": publication(job.get("discovered_at"))})
                             for item in HimalayasSource.parse_list([raw])]
                _himalayas_details[url] = monotonic(), fresh
                while len(_himalayas_details) > 200:
                    _himalayas_details.popitem(last=False)
                output.extend(fresh)
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                errors.append("Himalayas: не удалось подтвердить, что вакансия ещё открыта")
                from .domain import JobInput
                output.append(JobInput.model_validate(job).model_copy(update={"verified_at": now(), "verification_status": "verification_failed"}))
    return output, errors


def discovery_plan(base: list[dict[str, str]], title: str, previous: dict[str, Any],
                   budget: int) -> tuple[list[dict[str, str]], int]:
    """Try requested titles upstream, then rotate queries after an empty run."""
    if not base:
        return [], 0
    countries = list(dict.fromkeys(row["country"] for row in base))
    requested = [{**base[0], "country": country, "query": term[:150]}
                 for country in countries for term in phrases(title)]
    plan = []
    seen = set()
    for row in requested + base:
        key = row["query"].casefold(), row["country"]
        if key not in seen:
            plan.append(row)
            seen.add(key)
    offset = 0
    if previous.get("matched") == 0 and len(plan) > budget:
        offset = (int(previous.get("query_offset", 0)) + budget) % len(plan)
    return plan[offset:] + plan[:offset], offset


def run_saved_search(search_id: str, session_factory: Any = SessionLocal,
                     adapters: Any = ADAPTERS, use_cache: bool = True, *,
                     enqueue_without_credentials: bool = False) -> None:
    started = now()
    progress = advance({}, "starting", "Начинаем поиск по резюме и сохранённым фильтрам", done=0, total=0)
    with session_factory() as db:
        last_run = db.scalar(select(Audit.detail).where(Audit.kind == "search_completed",
            Audit.detail["search_id"].as_string() == search_id).order_by(Audit.id.desc()).limit(1))
        previous = (last_run or {}).get("progress", {})
        claimed = db.execute(update(SavedSearch).where(
            SavedSearch.id == search_id,
            (SavedSearch.status != "running") | (SavedSearch.started_at < started - timedelta(minutes=20)),
        ).values(status="running", started_at=started, completed_at=None, errors=[], progress=progress)
          .returning(SavedSearch.id)).scalar_one_or_none()
        db.commit()
    if not claimed:
        return
    inputs: list[Any] = []
    errors: list[str] = []
    sources: list[Source] = []
    source_diagnostics: dict[str, Any] = {}

    def report(stage: str, message: str, level: str = "info", **counts: Any) -> None:
        nonlocal progress
        progress = advance(progress, stage, message, level, **counts)
        with session_factory() as db:
            db.execute(update(SavedSearch).where(
                SavedSearch.id == search_id, SavedSearch.started_at == started, SavedSearch.status == "running",
            ).values(progress=progress))
            db.commit()

    try:
        with session_factory() as db:
            search = db.get(SavedSearch, search_id)
            if not search:
                return
            filters = SearchFilters.model_validate(search.filters)
            candidate = db.get(Candidate, 1)
            policy = policy_for(candidate.facts if candidate else {})
            window_days = policy.repeat_days if last_run is not None else policy.initial_days
            if previous.get("matched") == 0:
                window_days = max(window_days, policy.initial_days)
            sources = [source for source in db.scalars(select(Source).where(Source.enabled.is_(True)))
                       if (not filters.provider or source.provider == filters.provider)
                       and (source.provider in {"remotive", "arbeitnow", "himalayas", "linkedin"} or not phrases(filters.company) or
                            any(term in source.company.casefold() for term in phrases(filters.company)))]
            if not sources:
                raise ValueError("Нет включённых источников, соответствующих компании и платформе")
            from .searches import search_profile
            profile = search_profile(db, search.resume_id)
            if filters.direction:
                profile = profile.model_copy(update={"search_direction": filters.direction})
            budget = min(policy.source_page_budget, max(1, policy.source_request_budget // 3))
            if filters.work_mode == "remote":
                budget = max(1, budget // 2)
            plan, offset = discovery_plan(policy.plan_for_profile(profile, filters.direction),
                                          filters.title, previous, budget)
            progress["query_offset"] = offset
            db.commit()
        country = ""
        if any(source.provider == "himalayas" for source in sources):
            from .domain import _countries
            places = profile.search_locations or [profile.location]
            countries = {name for place in places for name in _countries(place)}
            country = next(iter(countries)) if len(countries) == 1 else ""
        report("fetching", f"Загружаем источники: {len(sources)}", total=len(sources), done=0)

        async def fetch_all() -> None:
            semaphore = asyncio.Semaphore(3)
            done = 0
            async with httpx.AsyncClient(follow_redirects=False, timeout=30) as client:
                async def fetch_one(source: Source) -> None:
                    nonlocal done
                    async with semaphore:
                        import hashlib, json
                        signature = hashlib.sha256(json.dumps([plan, policy.model_dump(), profile.model_dump(),
                            filters.title, filters.work_mode, filters.posted_days or window_days], sort_keys=True).encode()).hexdigest()[:16]
                        key = workspace_id.get() + ":" + source.provider, source.board + (":" + signature if source.provider in {"himalayas", "linkedin"} else ""), source.company
                        cached = _cache.get(key) if use_cache else None
                        instance = None
                        try:
                            adapter = adapters.get(source.provider)
                            if not adapter:
                                raise ValueError(f"Неподдерживаемая платформа {source.provider}")
                            report("fetching", f"{source.company}: запрос к {source.provider}")
                            if cached and monotonic() - cached[0] < 300:
                                jobs = cached[1]
                                source_diagnostics[source.id] = {"provider": source.provider, "company": source.company,
                                    **_cache_diagnostics.get(key, {"complete": False}), "cached": True}
                                _cache.move_to_end(key)
                            else:
                                instance = adapter(client)
                                instance.page_budget = policy.source_page_budget
                                instance.request_budget = policy.source_request_budget
                                instance.per_query_pages = policy.per_query_pages
                                instance.search_plan = plan
                                if source.provider == "linkedin":
                                    instance.profile = profile
                                    instance.title_filter = filters.title
                                    instance.work_mode = filters.work_mode
                                    instance.posted_days = filters.posted_days or window_days
                                if isinstance(instance, HimalayasSource):
                                    jobs = await instance.fetch(source.board, source.company, country=country)
                                else:
                                    jobs = await instance.fetch(source.board, source.company)
                                source_diagnostics[source.id] = {"provider": source.provider, "company": source.company,
                                    **getattr(instance, "diagnostics", {"complete": True}), "checked_at": now().isoformat()}
                                _cache_diagnostics[key] = source_diagnostics[source.id]
                                if use_cache:
                                    _cache[key] = monotonic(), jobs
                                    while len(_cache) > 256 or sum(len(v[1]) for v in _cache.values()) > 30000:
                                        evicted, _ = _cache.popitem(last=False)
                                        _cache_diagnostics.pop(evicted, None)
                            verified_at = now() - timedelta(seconds=monotonic() - cached[0]) if cached and monotonic() - cached[0] < 300 else now()
                            inputs.extend(job.model_copy(update={
                                "verified_at": verified_at if source.provider in {"greenhouse", "ashby", "lever"} else job.verified_at,
                                "verification_status": "source_feed_confirmed" if source.provider in {"greenhouse", "ashby", "lever"} else job.verification_status,
                            }) for job in jobs)
                            source.error, source.synced_at = None, now()
                            message = f"{source.company}: получено {len(jobs)} вакансий"
                            if source.provider == "linkedin" and any(stop.get("reason") in {"search_unavailable", "detail_unavailable", "unverified_detail"}
                                    for stop in source_diagnostics[source.id].get("stops", [])):
                                source.error = "Часть описаний LinkedIn не удалось проверить; охват неполный"
                                errors.append(f"{source.company}: {source.error}")
                                source_diagnostics[source.id]["error"] = source.error
                        except Exception as exc:
                            status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                            source.error = f"HTTP {status}" if status else (
                                str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
                            errors.append(f"{source.company}: {source.error}")
                            source_diagnostics[source.id] = {"provider": source.provider, "company": source.company,
                                **getattr(instance, "diagnostics", {}), "complete": False, "error": source.error}
                            message = errors[-1]
                        done += 1
                        report("fetching", message, "error" if source.error else "info",
                               done=done, fetched=len(inputs), failures=len(errors))
                await asyncio.gather(*(fetch_one(source) for source in sources))

        try:
            asyncio.run(asyncio.wait_for(fetch_all(), timeout=480))
        except TimeoutError:
            if not inputs:
                raise
            errors.append("Общий бюджет времени исчерпан; сохранены результаты завершившихся источников")
        with session_factory() as db:
            for source in sources:
                db.execute(update(Source).where(Source.id == source.id).values(
                    error=source.error, synced_at=source.synced_at))
            db.commit()
        if not inputs and all(source.error for source in sources):
            raise ValueError("Не удалось загрузить ни один источник")
        checked_at = now()
        fresh = sum(published_today(job, checked_at) for job in inputs)
        unknown = sum(job.published_at is None for job in inputs)
        report("scoring", f"Всего: {len(inputs)}; за сегодня: {fresh}; без даты: {unknown}. Применяем фильтры и оцениваем по резюме",
               fresh=fresh, unknown_dates=unknown)
        with session_factory() as db:
            search = db.get(SavedSearch, search_id, populate_existing=True)
            if not search or search.status != "running":
                return
            from .source_lifecycle import missing_listings
            from .scoring_pipeline import score_batches
            closed = missing_listings(db, sources, inputs, source_diagnostics)
            batch = score_batches(db, search, inputs + closed, at=checked_at, window_days=window_days,
                enqueue_without_credentials=enqueue_without_credentials,
                progress=lambda done, total: report("scoring", f"Оценено {done} из {total} вакансий", done=done, total=total))
            results, count, funnel = batch["results"], batch["count"], batch["selection"]
            candidates = batch["himalayas"]
            if candidates:
                verified, verification_errors = verify_himalayas(candidates)
                errors.extend(verification_errors)
                refreshed, _ = make_results(db, search, verified, at=now(), persist=True, limit=None, window_days=window_days)
                prior = {row["canonical_url"]: row for row in candidates}
                for row in refreshed:
                    revision = prior.get(row["canonical_url"], {}).get("explanation", {}).get("source_update")
                    if revision:
                        row["explanation"]["source_update"] = revision
                candidate_urls = set(prior)
                results = [row for row in results if row["canonical_url"] not in candidate_urls] + refreshed
                from .vacancy_review import prepare_reviews
                refreshed = prepare_reviews(db, search, refreshed, queue=False,
                    enqueue_without_credentials=enqueue_without_credentials)
                from .top_vacancies import save_top_vacancies
                save_top_vacancies(db, search, refreshed)
            from .score_rules import ranking_key
            if filters.sort == "score":
                results.sort(key=ranking_key)
            from .vacancy_review import apply_decisions
            filtered_results = apply_decisions(db, results)
            count = max(0, count - (len(results) - len(filtered_results)))
            results = filtered_results
            from .top_vacancies import qualifies
            # Detail verification can add undated Himalayas jobs or remove closed ones.
            current_top = [row for row in results if qualifies(row, now())]
            top_count = len(current_top)
            review_count = sum(row.get("eligibility") == "unknown" and row.get("review_status") != "approved" for row in current_top)
            search.results, search.result_count = results[:500], count
            search.errors, search.status, search.completed_at = errors, "complete", now()
            search.progress = advance(progress, "complete", f"Готово: {count} результатов. "
                                      f"В подборке: {top_count}; на уточнение: {review_count}",
                                      matched=count, top_matched=top_count, top_review=review_count)
            search.progress["selection"] = funnel
            from .score_rules import VERSION
            search.progress["scoring_version"] = VERSION
            search.progress["source_diagnostics"] = source_diagnostics
            search.progress["complete"] = not errors and all(d.get("complete", True) for d in source_diagnostics.values())
            search.progress["search_window_days"] = window_days
            search.progress["direction"] = filters.direction
            search.progress["unique_vacancies"] = batch["unique_vacancies"]
            search.progress["duplicates"] = batch["duplicates"]
            search.progress["unknown_dates"] = unknown
            search.progress["closed_from_primary_feed"] = len(closed)
            linkedin = [d for d in source_diagnostics.values() if d["provider"] == "linkedin"]
            search.progress["discovery_queries"] = plan
            search.progress["integrations"] = {"linkedin": {"mode": "public_search" if linkedin else "not_selected",
                "automatic_discovery": bool(linkedin), "reason": ("Публичный поиск по выбранному резюме с проверкой описаний; охват ограничен."
                if linkedin else "Источник LinkedIn отключён или исключён фильтром платформы.")}}
            search.progress["source_counts"] = {source.provider: sum(job.provider == source.provider for job in inputs)
                                               for source in sources}
            from .notifications import enqueue_digest, release_selection_notifications, enqueue_search_report
            try:
                with db.begin_nested():
                    enqueue_digest(db, search, results)
                    queued = release_selection_notifications(db, enqueue_without_credentials=enqueue_without_credentials)
                    search.progress = {**search.progress, "telegram_queued": queued}
            except Exception:
                import logging
                logging.getLogger(__name__).error("Unable to queue search notifications")
                search.progress = {**search.progress, "notification_error": True}
            enqueue_search_report(db, search, enqueue_without_credentials=enqueue_without_credentials)
            from .services import audit
            audit(db, "search_completed", {"search_id": search.id, "started_at": started.isoformat(),
                  "completed_at": search.completed_at.isoformat(), "progress":
                  {key: value for key, value in search.progress.items() if key != "events"},
                  "errors": search.errors})
            db.commit()
    except Exception as exc:
        message = (str(exc) if isinstance(exc, ValueError) else
                   "Истекло время загрузки источников" if isinstance(exc, TimeoutError) else type(exc).__name__)
        with session_factory() as db:
            db.rollback()
            db.execute(update(SavedSearch).where(SavedSearch.id == search_id, SavedSearch.started_at == started).values(
                errors=errors + [message], status="failed", completed_at=now(),
                progress=advance(progress, "failed", message, "error")))
            search = db.get(SavedSearch, search_id, populate_existing=True)
            if search and publication(search.started_at) == publication(started):
                from .services import audit
                audit(db, "search_failed", {"search_id": search.id, "started_at": started.isoformat(),
                      "completed_at": search.completed_at.isoformat(), "errors": search.errors})
                from .notifications import enqueue_search_report
                enqueue_search_report(db, search, enqueue_without_credentials=enqueue_without_credentials)
            db.commit()
