from datetime import timedelta

from sqlalchemy import select

from jobpilot import cv_cache
from jobpilot.cv_concepts import ProjectConcept
from jobpilot.domain import Profile
from jobpilot.models import CVCaseCache, now
from test_tailoring import job


CASES = [ProjectConcept(title="Replay-safe payment ledger", steps=[
    "Design an idempotency ledger with atomic writes and replayable webhook events.",
    "Test duplicate delivery and interrupted transactions against ledger invariants."]),
    ProjectConcept(title="Traceable API rollout", steps=[
        "Instrument API boundaries with trace IDs and gate releases on typed contracts.",
        "Replay malformed payloads and compare error traces before promoting the release."])]


def test_cache_reuses_exact_cases_and_invalidates_changed_inputs(db, monkeypatch):
    calls = []
    monkeypatch.setattr(cv_cache, "suggest_projects", lambda *args: (calls.append(1) or CASES, ""))
    profile = Profile(resume_text="Jane\nBuilt Python APIs.")
    vacancy = job()
    first, _, hit = cv_cache.projects_for(db, profile, vacancy)
    assert first == CASES and not hit
    second, _, hit = cv_cache.projects_for(db, profile, vacancy)
    assert second == first and hit and len(calls) == 1
    for changed_profile, changed_job in [(profile.model_copy(update={"resume_text": "Changed CV"}), vacancy),
                                         (profile, vacancy.model_copy(update={"description": "Different responsibilities"}))]:
        cv_cache.projects_for(db, changed_profile, changed_job)
    assert len(calls) == 3
    cv_cache.projects_for(db, profile, vacancy, refresh=True)
    assert len(calls) == 4


def test_expired_or_corrupt_cache_never_returns_unvalidated_cases(db, monkeypatch):
    profile = Profile(resume_text="Jane\nPython");vacancy = job()
    db.add(CVCaseCache(key=cv_cache.case_key(profile, vacancy), projects=[{"title": "Fake", "steps": ["I built this at Google."]}],
                      note="", expires_at=now()+timedelta(hours=1)))
    db.commit()
    calls = []
    monkeypatch.setattr(cv_cache, "suggest_projects", lambda *args: (calls.append(1) or CASES, ""))
    result, _, hit = cv_cache.projects_for(db, profile, vacancy)
    assert result == CASES and not hit and len(calls) == 1
    row = db.scalar(select(CVCaseCache));row.expires_at = now()-timedelta(seconds=1);db.commit()
    cv_cache.projects_for(db, profile, vacancy)
    assert len(calls) == 2


def test_model_failure_is_short_lived_and_explicit_refresh_retries(db, monkeypatch):
    calls = []
    monkeypatch.setattr(cv_cache, "suggest_projects", lambda *args: (calls.append(1) or [], "Model unavailable"))
    profile = Profile(resume_text="Jane");vacancy = job()
    assert cv_cache.projects_for(db, profile, vacancy) == ([], "Model unavailable", False)
    assert cv_cache.projects_for(db, profile, vacancy) == ([], "Model unavailable", False)
    assert len(calls) == 1
    cv_cache.projects_for(db, profile, vacancy, refresh=True)
    assert len(calls) == 2
