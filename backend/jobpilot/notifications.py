"""Persisted, deduplicated search digests. Delivery errors never fail a search."""
import hashlib
import os
import re
import time
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal, session
from .http import authenticate
from .models import SavedSearch, SearchNotification, VacancyReview, now, uid
from .top_vacancies import WINDOW_HOURS, publication, selection_date, qualifies, top_rows
from .vacancy_identity import claim_delivery

router = APIRouter(dependencies=[Depends(authenticate)])


def channels() -> list[str]:
    config = settings()
    result = []
    if config.telegram_bot_token.get_secret_value() and config.telegram_chat_id:
        result.append("telegram")
    if config.resend_api_key.get_secret_value() and config.notification_email:
        result.append("email")
    return result


def enqueue_digest(db: Session, search: SavedSearch, results: list[dict[str, Any]]) -> None:
    from .vacancy_review import apply_decisions
    results = apply_decisions(db, results)
    for channel in channels():
        if channel == "telegram":
            continue  # Telegram receives every top vacancy individually, through the durable outbox below.
        fresh = []
        for job in results:
            if job["score"] < settings().notification_min_score or job.get("eligibility") == "rejected":
                continue
            key = hashlib.sha256(f"{channel}:{search.id}:{job['canonical_url']}".encode()).hexdigest()
            if claim_delivery(db, job, channel, legacy_keys=(key,)):
                fresh.append(job)
        if not fresh:
            continue
        lines = [f"JobPilot · {search.name[:120]}", f"Новых вакансий: {len(fresh)}"]
        for job in fresh[:8]:
            lines.append(f"{job['score']}/100 · {job['company'][:70]} · {job['title'][:100]}\n"
                         f"{job['location'][:120]}\n{job['canonical_url'][:400]}")
        if settings().public_app_url:
            lines.append("Все результаты: " + settings().public_app_url)
        message = "\n\n".join(lines)
        # Telegram caps messages at 4096 characters. Preserve full job links.
        while len(message) > 3900 and len(lines) > 3:
            lines.pop(-2 if settings().public_app_url else -1)
            message = "\n\n".join(lines)
        identity = hashlib.sha256(f"{channel}:{search.id}:{message}".encode()).hexdigest()
        if db.get(SearchNotification, identity) is None:
            db.add(SearchNotification(id=identity, search_id=search.id, channel=channel, message=message))


def enqueue_top_telegram(db: Session, search_id: str, jobs: list[dict[str, Any]], *,
                         enqueue_without_credentials: bool = False) -> int:
    if not enqueue_without_credentials and "telegram" not in channels():
        return 0
    from .vacancy_review import matching_reviews, context_hash, url_hash
    from .vacancy_identity import identity
    queued = 0
    current = now()
    for job in jobs:
        from .title_match import notification_allowed
        if not qualifies(job, current) or not notification_allowed(job):
            continue
        revision = job.get("explanation", {}).get("source_update")
        if not revision and (job.get("review_status") == "approved" or matching_reviews(db, job)):
            # A known URL may acquire a new title, then a new URL. Reserve new
            # aliases even when a review already suppresses this notification.
            claim_delivery(db, job)
            continue
        published = selection_date(job)
        assert published is not None
        key = hashlib.sha256(f"telegram-top-v1:{job['canonical_url']}:{revision}".encode()).hexdigest() if revision else hashlib.sha256(f"telegram-top-v1:{job['canonical_url']}".encode()).hexdigest()
        if not claim_delivery(db, job):
            continue
        message = (f"JobPilot · топ за 3 дня · {job['score']}/100\n\n"
                   f"{job['company'][:120]} · {job['title'][:240]}\n{job.get('location', '')[:200]}\n"
                   + (f"Публикация LinkedIn: {job['publication_label']} (на момент проверки; время оценочное)\n\n"
                      if job.get("publication_label") else
                      (f"Дата публикации неизвестна; обнаружено: {job.get('discovered_at')}\n\n" if not job.get('published_at') else
                       f"Опубликовано: {job['published_at']}\n\n"))
                   + (("LinkedIn · " + ' '.join(job.get('description', '').split())[:500] + "\n\n")
                      if job.get("provider") == "linkedin" else "") + job['canonical_url'])
        if job.get("application_url"):
            message += "\n\nApply: " + job["application_url"]
        explanation = job.get("explanation", {})
        if explanation.get("scoring_version", "").startswith("matching-v3"):
            label = {"priority": "Приоритетная", "promising": "Перспективная", "clarify": "Нужно уточнить"}.get(explanation.get("category", ""), "Подборка")
            message = (f"JobPilot · {'обновление вакансии' if revision else label} · "
                f"{explanation['score_min']}–{explanation['score_max']}/100\n\n"
                f"{job['company'][:120]} · {job['title'][:240]}\n{job.get('location', '')[:200]}\n"
                f"{explanation.get('direction', '')} · {explanation.get('resume_filename', '')}\n"
                f"{explanation.get('category_reason', '')}\n"
                + "\n".join(explanation.get("major_gaps", [])[:2]) + "\n"
                + "\n".join(explanation.get("uncertainties", [])[:2]) + "\n"
                f"Проверка: {job.get('verification_status', 'unverified')} · {job.get('verified_at') or '—'}\n"
                + (f"Дата публикации неизвестна; обнаружено: {job.get('discovered_at')}\n" if not job.get('published_at') else "")
                + job["canonical_url"])
            if job.get("application_url"):
                message += "\nApply: " + job["application_url"]
        if len(message.encode("utf-16-le")) // 2 > 4096:
            # Preserve the complete URL; truncate only descriptive text.
            score_label = f"{explanation['score_min']}–{explanation['score_max']}" if explanation.get("score_min") is not None else str(job["score"])
            message = f"JobPilot · {score_label}/100\n{job['canonical_url']}"
            if job.get("application_url"):
                message += "\nApply: " + job["application_url"]
        db.add(SearchNotification(id=key, search_id=search_id, channel="telegram", message=message,
                                  status="pending" if len(message.encode("utf-16-le")) // 2 <= 4096 else "failed",
                                  expires_at=min(published + timedelta(hours=WINDOW_HOURS),
                                                 publication(job.get("expires_at")) or published + timedelta(hours=WINDOW_HOURS)),
                                  error=None if len(message.encode("utf-16-le")) // 2 <= 4096 else "Ссылка превышает лимит сообщения Telegram"))
        review = db.scalar(select(VacancyReview).where(VacancyReview.url_hash == url_hash(job['canonical_url'])))
        if review is None:
            db.add(VacancyReview(id=uid(), url_hash=url_hash(job['canonical_url']), identity_key=identity(job),
                                 context_hash=context_hash(db, job), search_id=search_id, data=job,
                                 status='top_pending', notification_id=key))
        elif revision:
            review.data, review.notification_id, review.context_hash = job, key, context_hash(db, job)
        queued += 1
    return queued


def enqueue_search_report(db: Session, search: SavedSearch, *,
                          enqueue_without_credentials: bool = False) -> SearchNotification | None:
    """One idempotent run summary, including successful searches with an empty top."""
    if not enqueue_without_credentials and "telegram" not in channels():
        return None
    if search.status not in {"complete", "failed"} or not search.started_at or not search.completed_at:
        return None
    progress = search.progress or {}
    started = publication(search.started_at)
    completed = publication(search.completed_at)
    assert started is not None and completed is not None
    identity = hashlib.sha256(f"telegram-search-report-v1:{search.id}:{started.isoformat()}".encode()).hexdigest()
    existing = db.get(SearchNotification, identity)
    if existing is not None:
        return existing
    lines = ["JobPilot · отчёт поиска · топ за 3 дня", search.name[:120],
             completed.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M МСК")]
    if search.status == "failed":
        lines += ["Ошибка: не удалось завершить поиск.", "Предыдущие результаты сохранены; это не новый результат."]
    else:
        lines.append("Поиск завершён.")
        lines.append(f"Проверено: {progress.get('fetched', 0)}; найдено по фильтрам: {search.result_count}.")
        lines.append(f"Топ за 72 часа: {progress.get('top_matched', 0)}; "
                     f"на проверке географии: {progress.get('top_review', 0)}; "
                     f"новых уведомлений: {progress.get('telegram_queued', 0)}.")
        selection = progress.get("selection", {})
        if progress.get("scoring_version", "").startswith("matching-v3"):
            lines[0] = "JobPilot · отчёт поиска · оценка по 10 критериям"
            lines = lines[:4] + [
                f"Проверено: {progress.get('fetched', 0)}; уникальных ссылок: {progress.get('unique_vacancies', 0)}.",
                f"Подборка: {progress.get('top_matched', 0)}; новых уведомлений: {progress.get('telegram_queued', 0)}.",
                f"Категории: приоритетных {selection.get('priority', 0)}, перспективных {selection.get('promising', 0)}, "
                f"уточнить {selection.get('clarify', 0)}, низкий приоритет {selection.get('low', 0)}, исключено {selection.get('excluded', 0)}.",
                f"Даты публикации неизвестны: {progress.get('unknown_dates', 0)}. Окно поиска: {progress.get('search_window_days', 30)} дней.",
                "Охват: " + ("полный для подключённых источников" if progress.get('complete') else "неполный; подробности в диагностике"),
            ]
        lines.append(f"Отсеяно фильтрами: {selection.get('filters', 0)}; дубли: {selection.get('duplicates', 0)}.")
        lines.append("Расписание автопоиска — каждые 3 часа.")
        if search.errors:
            lines.append("Поиск завершён с ошибками отдельных источников.")
        if progress.get("notification_error"):
            lines.append("Ошибка: не удалось поставить уведомления о вакансиях в очередь.")
    if search.errors:
        lines.append(f"Ошибок: {len(search.errors)}.")
        for error in search.errors[:3]:
            detail = str(error)
            for secret in (settings().telegram_bot_token.get_secret_value(), settings().database_url,
                           settings().api_token.get_secret_value(), settings().resend_api_key.get_secret_value()):
                if secret:
                    detail = detail.replace(secret, "[SECRET]")
            detail = re.sub(r"(?:https?|postgresql(?:\+psycopg)?|sqlite)://\S+", "[URL]", detail)
            lines.append("• " + " ".join(detail.split())[:160])
    if settings().public_app_url:
        lines.append(settings().public_app_url.rstrip("/") + "/top")
    item = SearchNotification(id=identity, search_id=search.id, channel="telegram", message="\n".join(lines),
                              next_attempt=now() + timedelta(minutes=15))
    db.add(item)
    db.flush()
    return item


def release_selection_notifications(db: Session, *, enqueue_without_credentials: bool = False) -> int:
    """Wait for the whole queued cycle, then send one winning whole-resume assessment."""
    if db.scalar(select(SavedSearch.id).where(SavedSearch.status.in_(["queued", "running"])).limit(1)):
        return 0
    if not enqueue_without_credentials and "telegram" not in channels():
        return 0
    from .vacancy_review import prepare_reviews
    queued = 0
    for row in top_rows(db):
        search = db.get(SavedSearch, row.search_id)
        if search is None or not search.enabled or search.status == "archived" or row.data.get("notification_eligible") is False:
            continue
        reviewed = prepare_reviews(db, search, [row.data], enqueue_without_credentials=enqueue_without_credentials)
        queued += enqueue_top_telegram(db, search.id, reviewed, enqueue_without_credentials=enqueue_without_credentials)
    return queued


def combine_search_reports(db: Session) -> None:
    """Collapse finished searches from one run into a single Telegram message."""
    if db.scalar(select(SavedSearch.id).where(SavedSearch.status.in_(["queued", "running"])).limit(1)):
        return
    reports = list(db.scalars(select(SearchNotification).where(
        SearchNotification.channel == "telegram", SearchNotification.status == "pending",
        SearchNotification.message.like("JobPilot · отчёт поиска ·%"),
    ).order_by(SearchNotification.created_at, SearchNotification.id)))
    if len(reports) < 2:
        return
    groups: list[list[SearchNotification]] = []
    for report in reports:
        created = publication(report.created_at)
        previous = publication(groups[-1][-1].created_at) if groups else created
        if not groups or (created is not None and previous is not None and created - previous > timedelta(hours=1)):
            groups.append([report])
        else:
            groups[-1].append(report)
    for group in groups:
        buckets: list[list[tuple[SearchNotification, str]]] = []
        suffix = settings().public_app_url.rstrip("/") + "/top" if settings().public_app_url else ""
        for report in group:
            parts = report.message.splitlines()
            name = parts[1] if len(parts) > 1 else "Поиск"
            status = ("ошибка поиска" if any("не удалось завершить поиск" in part for part in parts) else
                      "ошибка уведомлений" if any("не удалось поставить уведомления" in part for part in parts) else
                      "ошибки источников" if any("с ошибками" in part.casefold() for part in parts) else "готово")
            entry = "\n".join([f"• {name}: {status}", *[part for part in parts if part.startswith(
                ("• ", "Проверено:", "Топ за", "Отсеяно", "Подборка:", "Категории:", "Даты публикации", "Охват:"))]])
            size = sum(len(item[1].encode("utf-16-le")) // 2 + 1 for item in buckets[-1]) if buckets else 0
            if not buckets or size + len(entry.encode("utf-16-le")) // 2 + len(suffix) + 100 > 3800:
                buckets.append([])
            buckets[-1].append((report, entry))
        for bucket in buckets:
            if len(bucket) < 2:
                continue
            lines = ["JobPilot · общий отчёт поиска · оценка по 10 критериям" if any("10 критериям" in report.message for report, _ in bucket)
                     else "JobPilot · общий отчёт поиска · топ за 3 дня"]
            lines.extend(entry for _, entry in bucket)
            if suffix:
                lines.append(suffix)
            anchor = bucket[0][0]
            anchor.message = "\n".join(lines)
            anchor.next_attempt = max(publication(report.next_attempt) or now() for report, _ in bucket)
            for duplicate, _ in bucket[1:]:
                duplicate.status = "superseded"


def deliver_pending(*, only_ids: list[str] | None = None, batch_size: int = 20) -> None:
    config = settings()
    if not channels():
        return
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            if not db.scalar(text("SELECT pg_try_advisory_xact_lock(804224)")):
                return
        if only_ids is None:
            from .vacancy_review import enqueue_pending_reviews
            enqueue_pending_reviews(db)
            # New scheduled summaries carry counts. Retire only legacy quiet summaries.
            for report in db.scalars(select(SearchNotification).where(
                    SearchNotification.channel == "telegram", SearchNotification.status == "pending",
                    (SearchNotification.message.like("JobPilot · отчёт поиска · топ за 3 дня%")) |
                    (SearchNotification.message.like("JobPilot · общий отчёт поиска · топ за 3 дня%")) |
                    (SearchNotification.message.like("JobPilot · LinkedIn · отчёт за 3 дня%")))):
                lowered = report.message.casefold()
                if "Проверено:" not in report.message and not any(word in lowered for word in ("ошиб", "недоступн", "не удалось")):
                    report.status = "superseded"
            combine_search_reports(db)
        query = select(SearchNotification).where(
            SearchNotification.status == "pending",
            (SearchNotification.next_attempt <= now()) | (SearchNotification.expires_at <= now()),
            SearchNotification.channel.in_(channels()),
        ).order_by(SearchNotification.created_at).limit(batch_size)
        if only_ids is not None:
            query = query.where(SearchNotification.id.in_(only_ids))
        pending = list(db.scalars(query))
        last_telegram = 0.0
        batch_started = time.monotonic()
        with httpx.Client(timeout=15) as client:
            for item in pending:
                if time.monotonic() - batch_started > 75:
                    break
                expiry = publication(item.expires_at) if item.expires_at else None
                if expiry is not None and expiry <= now():
                    item.status = "expired"
                    continue
                if item.channel not in channels():
                    continue
                item.attempts += 1
                try:
                    if item.channel == "telegram":
                        spacing = 3.1 if config.telegram_chat_id.startswith("-") else 1.1
                        delay = spacing - (time.monotonic() - last_telegram)
                        if delay > 0:
                            time.sleep(delay)
                        payload: dict[str, Any] = {"chat_id": config.telegram_chat_id, "text": item.message,
                                                   "disable_web_page_preview": True}
                        review = db.scalar(select(VacancyReview).where(VacancyReview.notification_id == item.id))
                        if review:
                            from .vacancy_review import context_hash, eligible_for_review, matches_search
                            from .title_match import notification_allowed
                            if (not notification_allowed(review.data) or review.status not in {"pending", "top_pending"} or review.context_hash != context_hash(db, review.data)
                                    or not matches_search(db, review)
                                    or (review.status == "pending" and not eligible_for_review(review.data))):
                                item.status = "superseded"
                                continue
                            buttons = [{"text": "❌ Отклонить", "callback_data": f"vr:r:{review.id}"}]
                            if review.status == "pending":
                                buttons.insert(0, {"text": "✅ Подтвердить", "callback_data": f"vr:a:{review.id}"})
                            payload["reply_markup"] = {"inline_keyboard": [buttons]}
                        response = client.post(
                            f"https://api.telegram.org/bot{config.telegram_bot_token.get_secret_value()}/sendMessage",
                            json=payload)
                        response.raise_for_status()
                        last_telegram = time.monotonic()
                        if not response.json().get("ok"):
                            raise ValueError("Telegram rejected the message")
                        message_id = response.json().get("result", {}).get("message_id")
                        item.provider_message_id = str(message_id) if message_id is not None else None
                    else:
                        response = client.post("https://api.resend.com/emails",
                            headers={"Authorization": "Bearer " + config.resend_api_key.get_secret_value(),
                                     "Idempotency-Key": item.id},
                            json={"from": config.notification_from, "to": [config.notification_email],
                                  "subject": "JobPilot · новые вакансии", "text": item.message})
                        response.raise_for_status()
                    item.status, item.error = "sent", None
                except Exception as exc:
                    # HTTP exception strings contain request URLs, including bot tokens.
                    item.error = (f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError)
                                  else type(exc).__name__)
                    if item.channel == "telegram" and isinstance(exc, httpx.HTTPStatusError):
                        try:
                            description = str(exc.response.json().get("description", ""))
                            description = description.replace(config.telegram_bot_token.get_secret_value(), "[TOKEN]")
                            description = re.sub(r"https?://\S+", "[URL]", description)
                            item.error += ": " + description[:220]
                            if exc.response.status_code == 403:
                                me = client.get(f"https://api.telegram.org/bot{config.telegram_bot_token.get_secret_value()}/getMe")
                                username = str(me.json().get("result", {}).get("username", ""))
                                if re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
                                    item.error += f" (бот @{username})"
                        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                            pass
                    retry = 0
                    if isinstance(exc, httpx.HTTPStatusError):
                        try:
                            retry = int(exc.response.headers.get("Retry-After", "0"))
                        except ValueError:
                            pass
                        try:
                            retry = max(retry, int(exc.response.json().get("parameters", {}).get("retry_after", 0)))
                        except (ValueError, TypeError, AttributeError):
                            pass
                    item.next_attempt = now() + timedelta(seconds=max(retry, min(3600, 60 * 2 ** min(item.attempts, 6))))
                    if item.attempts >= 8:
                        item.status = "failed"
                    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                        # Honour the chat-wide cooldown for the rest of this batch too.
                        for remaining in pending[pending.index(item) + 1:]:
                            if remaining.channel == item.channel:
                                remaining.next_attempt = item.next_attempt
                        break
        db.commit()


@router.get("/notifications/status")
def notification_status(db: Session = Depends(session)) -> dict[str, Any]:
    rows = db.execute(select(SearchNotification.status, func.count()).group_by(SearchNotification.status)).all()
    latest_error = db.scalar(select(SearchNotification.error).where(SearchNotification.error.is_not(None))
                             .order_by(SearchNotification.created_at.desc()).limit(1))
    telegram_rows = db.execute(select(SearchNotification.status, func.count()).where(
        SearchNotification.channel == "telegram").group_by(SearchNotification.status)).all()
    return {"telegram": "telegram" in channels(), "email": "email" in channels(), "telegram_counts": dict(telegram_rows),
            "recipient": settings().notification_email, "counts": dict(rows), "last_error": latest_error}


@router.post("/notifications/test")
def test_notifications(db: Session = Depends(session)) -> dict[str, int]:
    if not channels():
        raise HTTPException(409, "Добавьте Telegram или Resend в секреты хостинга")
    search_id = db.scalar(select(SavedSearch.id).limit(1))
    if not search_id:
        raise HTTPException(409, "Сначала создайте поиск")
    for channel in channels():
        db.add(SearchNotification(id=hashlib.sha256(uid().encode()).hexdigest(), search_id=search_id,
                                  channel=channel, message="JobPilot · проверка уведомлений. Подключение работает."))
    db.commit()
    return {"queued": len(channels())}


@router.post("/notifications/dispatch")
def dispatch_notifications(db: Session = Depends(session)) -> dict[str, Any]:
    # The daily runner can wake the web service after searching in PostgreSQL.
    # Credentials for delivery remain only on Render.
    for search in db.scalars(select(SavedSearch).where(
            SavedSearch.status == "complete", SavedSearch.enabled.is_(True))):
        enqueue_digest(db, search, search.results)
    # Cloud search jobs have database credentials; the bot token stays on Render.
    for row in top_rows(db):
        if db.get(SavedSearch, row.search_id) is not None:
            enqueue_top_telegram(db, row.search_id, [row.data])
    db.commit()
    deliver_pending()
    return notification_status(db)


@router.post("/notifications/deployment-test")
def deployment_test(db: Session = Depends(session)) -> dict[str, Any]:
    if "telegram" not in channels():
        raise HTTPException(409, "Telegram не настроен: нужны TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID на Render")
    commit = os.environ.get("RENDER_GIT_COMMIT", "local")
    item = queue_deployment_test(db, commit)
    db.commit()
    deliver_pending(only_ids=[item.id], batch_size=1)
    db.refresh(item)
    return {"id": item.id, "commit": commit, "status": item.status,
            "provider_message_id": item.provider_message_id, "error": item.error}


def queue_deployment_test(db: Session, commit: str) -> SearchNotification:
    identity = hashlib.sha256(f"telegram-deployment-test:{commit}".encode()).hexdigest()
    item = db.get(SearchNotification, identity)
    if item is None:
        search_id = db.scalar(select(SavedSearch.id).limit(1))
        if not search_id:
            raise HTTPException(409, "Сначала создайте поиск")
        item = SearchNotification(id=identity, search_id=search_id, channel="telegram",
                                  message=f"JobPilot · новый деплой {commit[:12]}\n\n"
                                          "Тест Telegram: подключение работает.\n"
                                          "Подборка по десяти критериям: приоритетные, перспективные и требующие уточнения.\n"
                                          f"{settings().public_app_url.rstrip('/')}/top")
        db.add(item)
        db.flush()
    return item
