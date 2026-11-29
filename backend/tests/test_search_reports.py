from datetime import timedelta
from pathlib import Path
import runpy
import json
import httpx

from pydantic import SecretStr
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from jobpilot import notifications, searches
from jobpilot.config import settings
from jobpilot.models import SavedSearch, SearchNotification, Source, VacancyReview, now
from jobpilot.search_runner import run_saved_search
from test_notifications import enable, search
from test_saved_searches import setup_resumes, vacancy


def reports(db):
    return [row for row in db.scalars(select(SearchNotification)) if "отчёт поиска" in row.message]


def test_successful_empty_searches_report_counts_once_per_attempt(db, monkeypatch):
    enable(monkeypatch)
    value = search(db)
    value.status = "complete"
    value.started_at, value.completed_at = now() - timedelta(minutes=1), now()
    value.progress = {"fetched": 123, "done": 2, "total": 2, "top_matched": 0, "telegram_queued": 0}
    first = notifications.enqueue_search_report(db, value)
    assert "Проверено: 123" in first.message and "Топ за 72 часа: 0" in first.message
    value.started_at += timedelta(seconds=1)
    value.errors = ["Источник недоступен"]
    first = notifications.enqueue_search_report(db, value)
    db.commit()
    assert notifications.enqueue_search_report(db, value).id == first.id
    assert "Источник недоступен" in first.message and "МСК" in first.message
    assert "123" in first.message
    value.started_at += timedelta(seconds=1)
    notifications.enqueue_search_report(db, value)
    db.commit()
    assert len(reports(db)) == 3


def test_successful_summary_survives_delivery_and_has_provider_ack(db, monkeypatch):
    enable(monkeypatch)
    value = search(db)
    value.status = "complete"
    value.started_at, value.completed_at = now() - timedelta(minutes=1), now()
    value.progress = {"fetched": 123, "top_matched": 0}
    summary = notifications.enqueue_search_report(db, value)
    summary.next_attempt = now() - timedelta(seconds=1)
    db.commit()
    monkeypatch.setattr(notifications, "SessionLocal", sessionmaker(db.bind, expire_on_commit=False))
    calls = []
    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert "Проверено: 123" in body["text"]
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 777}})
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(handler)))
    notifications.deliver_pending()
    db.refresh(summary)
    assert summary.status == "sent" and str(summary.provider_message_id) == "777"
    assert len(calls) == 1


def test_error_reports_are_combined_before_delivery(db, monkeypatch):
    enable(monkeypatch)
    first = search(db)
    second = search(db)
    second.name = "Другой профиль"
    for value, count in ((first, 2), (second, 0)):
        value.status = "complete"
        value.errors = [f"Ошибка источника {count}"]
        value.started_at, value.completed_at = now() - timedelta(minutes=2), now()
        value.progress = {"top_matched": count, "telegram_queued": count}
        report = notifications.enqueue_search_report(db, value)
        report.next_attempt = now() - timedelta(seconds=1)
    db.commit()
    notifications.combine_search_reports(db)
    db.commit()
    rows = list(db.scalars(select(SearchNotification)))
    pending = [row for row in rows if row.status == "pending"]
    assert len(pending) == 1
    assert "ошибки источников" in pending[0].message
    assert "Другой профиль" in pending[0].message
    assert "Ошибка источника 2" in pending[0].message
    assert len([row for row in rows if row.status == "superseded"]) == 1


def test_large_groups_of_error_reports_are_split_within_telegram_limit(db, monkeypatch):
    enable(monkeypatch)
    first = search(db)
    for index in range(15):
        value = first if index == 0 else SavedSearch(name=f"Поиск {index}", resume_id=first.resume_id, filters={})
        if index:
            db.add(value); db.flush()
        value.status = "complete"
        value.started_at, value.completed_at = now() - timedelta(minutes=2), now()
        value.errors = [f"Источник-{index:02d}-{number}: " + "x" * 130 for number in range(3)]
        notifications.enqueue_search_report(db, value)
    db.commit()
    notifications.combine_search_reports(db)
    db.commit()
    pending = list(db.scalars(select(SearchNotification).where(SearchNotification.status == "pending")))
    assert len(pending) > 1
    assert all(len(item.message.encode("utf-16-le")) // 2 <= 4096 for item in pending)
    combined = "\n".join(item.message for item in pending)
    assert all(f"Источник-{index:02d}-0" in combined for index in range(15))


def test_cloud_run_queues_top_without_bot_secrets_and_stays_quiet_on_repeats(db, monkeypatch):
    monkeypatch.setattr(settings(), "telegram_bot_token", SecretStr(""))
    monkeypatch.setattr(settings(), "telegram_chat_id", "")
    first, _ = setup_resumes(db)
    value = SavedSearch(name="Frontend", resume_id=first.id, filters={})
    db.add(value); db.commit()
    value.filters = {"min_score": 0}
    db.add(Source(provider="ashby", company="Acme", board="acme")); db.commit()
    monkeypatch.setattr(searches, "evaluate", lambda *args: {"score": 80, "score_min": 80, "score_max": 80,
        "category": "promising", "scoring_version": "matching-v3.0", "eligibility": "eligible"})
    class Adapter:
        def __init__(self, client): pass
        async def fetch(self, *args):
            return [vacancy().model_copy(update={"published_at": now() - timedelta(days=1)})]
    factory = sessionmaker(db.bind, expire_on_commit=False)
    for expected_new in (1, 0):
        run_saved_search(value.id, factory, {"ashby": Adapter}, False, enqueue_without_credentials=True)
        db.refresh(value)
        assert value.status == "complete" and value.result_count == 1
        assert value.progress["top_matched"] == 1 and value.progress["telegram_queued"] == expected_new
    assert len(reports(db)) == 2
    assert len(list(db.scalars(select(SearchNotification)))) == 3


def test_failed_search_reports_failure_instead_of_old_result_count(db, monkeypatch):
    value = search(db)
    value.results, value.result_count = [{"title": "old"}], 99
    db.commit()
    run_saved_search(value.id, sessionmaker(db.bind, expire_on_commit=False), {}, False,
                     enqueue_without_credentials=True)
    db.refresh(value)
    message = reports(db)[0].message
    assert value.status == "failed" and value.result_count == 99
    assert "Ошибка: не удалось" in message and "Предыдущие результаты сохранены" in message
    assert "99" not in message and "Нет включённых источников" in message


def test_unknown_geography_remains_visible_and_review_notification_is_not_duplicated(db, monkeypatch):
    first, _ = setup_resumes(db)
    value = SavedSearch(name="Frontend", resume_id=first.id, filters={})
    db.add_all([value, Source(provider="ashby", company="Acme", board="acme")]); db.commit()
    monkeypatch.setattr(searches, "evaluate", lambda *args: {"score": 80, "score_min": 80, "score_max": 90,
        "category": "clarify", "scoring_version": "matching-v3.0", "eligibility": "unknown"})
    class Adapter:
        def __init__(self, client): pass
        async def fetch(self, *args): return [vacancy()]
    run_saved_search(value.id, sessionmaker(db.bind, expire_on_commit=False), {"ashby": Adapter}, False,
                     enqueue_without_credentials=True)
    db.refresh(value)
    assert value.progress["top_matched"] == 1 and value.progress["top_review"] == 1
    assert value.progress["telegram_queued"] == 0 and len(reports(db)) == 1
    review = db.scalar(select(VacancyReview))
    assert review.status == "pending"
    assert "вакансия на проверке" in db.get(SearchNotification, review.notification_id).message


def test_partial_source_failure_keeps_matching_count_and_warning(db, monkeypatch):
    first, _ = setup_resumes(db)
    value = SavedSearch(name="Frontend", resume_id=first.id, filters={})
    db.add(value)
    db.add_all([Source(provider="ashby", company="Acme", board="good"),
                Source(provider="ashby", company="Broken", board="bad")]); db.commit()
    class Adapter:
        def __init__(self, client): pass
        async def fetch(self, board, *args):
            if board == "bad":
                raise ValueError("Источник недоступен")
            return []
    run_saved_search(value.id, sessionmaker(db.bind, expire_on_commit=False), {"ashby": Adapter}, False,
                     enqueue_without_credentials=True)
    db.refresh(value)
    message = reports(db)[0].message
    assert value.status == "complete" and "с ошибками отдельных источников" in message
    assert "Broken: Источник недоступен" in message


def test_notification_queue_failure_is_reported_even_when_search_succeeds(db, monkeypatch):
    first, _ = setup_resumes(db)
    value = SavedSearch(name="Frontend", resume_id=first.id, filters={})
    db.add_all([value, Source(provider="ashby", company="Acme", board="acme")]); db.commit()
    monkeypatch.setattr(searches, "evaluate", lambda *args: {"score": 90, "eligibility": "eligible"})
    class Adapter:
        def __init__(self, client): pass
        async def fetch(self, *args): return [vacancy()]
    def fail_queue(*args, **kwargs):
        raise RuntimeError("unavailable")
    monkeypatch.setattr(notifications, "enqueue_top_telegram", fail_queue)
    run_saved_search(value.id, sessionmaker(db.bind, expire_on_commit=False), {"ashby": Adapter}, False,
                     enqueue_without_credentials=True)
    db.refresh(value)
    assert value.status == "complete" and value.progress["notification_error"] is True
    assert "не удалось поставить уведомления" in reports(db)[0].message


def test_report_skips_running_attempts_and_redacts_credentials(db, monkeypatch):
    enable(monkeypatch)
    value = search(db)
    value.status, value.started_at = "running", now()
    assert notifications.enqueue_search_report(db, value) is None
    value.status, value.completed_at = "failed", now()
    value.errors = ["secret-bot-token https://example.com/private?token=hidden"]
    item = notifications.enqueue_search_report(db, value)
    assert "secret-bot-token" not in item.message and "hidden" not in item.message


def test_linkedin_report_sql_is_idempotent_bounded_and_valid_for_existing_outbox():
    module = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/prepare_linkedin_report.py"))
    prepare = module["prepare"]
    record = {"run_started_at": now().isoformat(), "checked": 4, "verified": 0,
              "inserted": 0, "accepted": 0, "pending": 0, "error": "source_unavailable"}
    sql = prepare(record)
    assert "INSERT INTO" in prepare({**record, "checked": 40})
    assert sql == prepare(record) and "ON CONFLICT (id) DO NOTHING" in sql
    assert "INSERT INTO search_notifications" in sql
    for override in ({"checked": 41}, {"accepted": 1}, {"checked": True},
                     {"error": "arbitrary secret"}, {"run_started_at": "2026-01-01T00:00:00Z"}):
        with pytest.raises(ValueError):
            prepare({**record, **override})
