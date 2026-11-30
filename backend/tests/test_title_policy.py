"""Role names and confirmed scores are independent notification admission rules."""
import pytest
from sqlalchemy import select

from jobpilot.domain import Profile, evaluate
from jobpilot.models import SearchNotification
from jobpilot.notifications import enqueue_top_telegram
from jobpilot.title_match import match_title, notification_allowed
from jobpilot.top_vacancies import qualifies
from jobpilot.vacancy_review import eligible_for_review, prepare_reviews
from test_matching_v3 import job, profile
from test_notifications import job as fixture_job, search


@pytest.mark.parametrize("title", ["Country Manager, Brazil", "Country Manager, AI", "Sales Manager", "Customer Success Manager",
    "ServiceDesk Engineer", "Support Engineer", "DevOps Engineer", "Senior Android Engineer", "Data Scientist", "Product Designer"])
def test_unrelated_title_is_excluded_even_with_a_perfect_software_description(title):
    source = job(title=title)
    result = evaluate(source, profile())
    assert result["title_match"]["status"] != "matched"
    assert result["category"] == "excluded" and not result["recommendable"] and not result["potential_match"]
    assert len(result["criteria"]) == 10


@pytest.mark.parametrize("title", ["Frontend Engineer", "React Developer", "Senior Full-Stack Engineer", "Python Backend Engineer", "Software Engineer", "Product Engineer"])
def test_related_title_aliases_are_supported_by_a_fullstack_resume(title):
    assert match_title(title, profile())["status"] == "matched"


@pytest.mark.parametrize("score,accepted", [(69, False), (70, True), (71, True)])
def test_same_confirmed_floor_applies_to_top_and_review_cards(db, score, accepted):
    value = search(db)
    candidate = {**fixture_job(), "score": score, "eligibility": "unknown"}
    candidate["explanation"] = {**candidate["explanation"], "score_min": score, "score_max": 100}
    assert notification_allowed(candidate) is accepted
    assert eligible_for_review(candidate) is accepted
    prepare_reviews(db, value, [candidate], enqueue_without_credentials=True)
    assert bool(list(db.scalars(select(SearchNotification)))) is accepted


def test_optimistic_score_or_forged_stale_title_cannot_bypass_delivery_policy(db):
    value = search(db)
    candidate = fixture_job()
    candidate["explanation"] = {**candidate["explanation"], "score_min": 69, "score_max": 99}
    assert not qualifies(candidate) and enqueue_top_telegram(db, value.id, [candidate], enqueue_without_credentials=True) == 0
    candidate["explanation"]["score_min"] = 99
    candidate["title"] = "Country Manager, Brazil"
    assert not notification_allowed(candidate) and not qualifies(candidate)


def test_headline_prevents_a_react_skill_from_turning_mobile_or_ai_into_frontend():
    candidate = Profile(resume_text="Jane Doe\nApplied AI Engineer\nReact Python LLM", active_resume_id="r", resume_filename="Frontend.pdf")
    assert match_title("Applied AI Engineer", candidate)["status"] == "matched"
    assert match_title("Frontend Engineer", candidate)["status"] == "mismatch"
    assert match_title("React Native Engineer", profile())["status"] == "mismatch"


def test_old_unverified_legacy_alert_is_retired_before_any_telegram_request(db, monkeypatch):
    from contextlib import contextmanager
    from jobpilot import telegram
    from jobpilot.models import Outbox
    from test_notifications import enable
    enable(monkeypatch)
    row = Outbox(message="🔥 99/100 · Country Manager, Brazil\nhttps://example.org/unrelated")
    db.add(row); db.commit()
    @contextmanager
    def factory():
        yield db
    monkeypatch.setattr(telegram, "SessionLocal", factory)
    monkeypatch.setattr(telegram.httpx, "post", lambda *a, **k: pytest.fail("Unqualified alert must never be sent"))
    telegram.deliver_outbox()
    assert row.status == "dead" and row.error == "VacancyNotificationPolicy"
