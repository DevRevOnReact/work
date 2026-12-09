import hashlib
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from jobpilot.api import app
from jobpilot.config import settings
from jobpilot.db import session
from jobpilot.domain import JobInput
from jobpilot.models import Candidate, RecruitmentOutcome, Resume, ResumeFile, SavedSearch, SearchAssessment, Source, VacancyRecord, now
from jobpilot.search_runner import run_saved_search
from jobpilot.searches import make_results
from jobpilot.top_vacancies import top_rows
from jobpilot.title_match import VERSION as TITLE_VERSION
from test_matching_v3 import CV, job


def install(db):
    content = CV.encode()
    resume = Resume(filename="Danil_Reviakin_Full_Stack.txt", variant="full-stack", storage_key="cv.txt", sha256=hashlib.sha256(content).hexdigest())
    db.add(resume); db.flush()
    db.add(ResumeFile(resume_id=resume.id, content=content))
    settings().store_resume_files_in_db = True
    candidate = db.get(Candidate, 1)
    candidate.facts = {**candidate.facts, "location": "Batumi, Georgia", "resumes": {resume.id: {"text": CV}}}
    search = SavedSearch(name="Full-stack", resume_id=resume.id, filters={"direction": "fullstack"})
    db.add_all([search, Source(provider="ashby", company="Example", board="example")]); db.commit()
    return search


def test_actual_runner_preserves_unknown_dates_reserve_and_quoted_exclusions(db):
    search = install(db)
    current = job().model_copy(update={"provider": "ashby", "published_at": now()})
    jobs = [current,
        current.model_copy(update={"canonical_url": "https://example.org/jobs/2", "external_id": "2", "published_at": None}),
        current.model_copy(update={"canonical_url": "https://example.org/jobs/3", "external_id": "3", "published_at": now() - timedelta(days=40)}),
        current.model_copy(update={"canonical_url": "https://example.org/jobs/4", "external_id": "4", "description": "React required. Build forms. Must reside in Germany."})]
    class Adapter:
        def __init__(self, client):
            self.diagnostics = {"complete": False, "pages": 2, "stops": [{"reason": "page_budget"}]}
        async def fetch(self, *args):
            return jobs
    run_saved_search(search.id, sessionmaker(db.bind, expire_on_commit=False), {"ashby": Adapter}, False)
    db.refresh(search)
    assert search.status == "complete", search.errors
    assert search.progress["complete"] is False
    rows = list(db.scalars(select(SearchAssessment)))
    assert len(rows) == 4
    assert {r.pool for r in rows} == {"active", "reserve", "unknown_date"}
    excluded = next(r for r in rows if r.category == "excluded")
    assert any(c["status"] == "incompatible" and c["quote"] for c in excluded.explanation["constraints"])
    assert all(len(r.explanation["criteria"]) == 10 for r in rows)
    assert len(top_rows(db)) == 1


def test_archive_reevaluation_and_outcome_keep_original_resume_and_rule_version(db, monkeypatch):
    search = install(db)
    vacancy = job().model_copy(update={"published_at": now(), "location": "Remote Germany", "description": job().description + " Must reside in Germany."})
    make_results(db, search, [vacancy], persist=True, window_days=30)
    db.commit()
    app.dependency_overrides[session] = lambda: db
    try:
        client = TestClient(app)
        response = client.get(f"/searches/{search.id}/assessments?category=excluded")
        assert response.status_code == 200 and response.json()["total"] == 1
        candidate = db.get(Candidate, 1)
        candidate.facts = {**candidate.facts, "location": "Germany"}
        db.commit()
        assert client.post(f"/searches/{search.id}/reevaluate").json()["evaluated"] == 1
        response = client.get(f"/searches/{search.id}/assessments").json()
        item = response["items"][0]
        assert item["category"] != "excluded" and item["discovered_at"]
        assert client.post("/recruitment-outcomes", json={"vacancy_id": item["vacancy_id"], "search_id": search.id,
            "status": "interview"}).status_code == 200
        outcome = db.scalar(select(RecruitmentOutcome))
        from jobpilot.score_rules import VERSION
        assert outcome.resume_id == search.resume_id and outcome.scoring_version == VERSION
        assert outcome.assessment["score_min"] == sum(c["score_min"] for c in outcome.assessment["criteria"])
    finally:
        app.dependency_overrides.clear()


def test_meaningful_source_updates_preserve_discovery_time_and_history(db):
    from jobpilot.models import Audit
    search = install(db)
    original = job().model_copy(update={"published_at": now()})
    make_results(db, search, [original], persist=True)
    db.commit()
    record = db.scalar(select(VacancyRecord))
    discovered = record.first_seen
    revised = original.model_copy(update={"salary": "USD 90k-100k/year"})
    results, _ = make_results(db, search, [revised], persist=True)
    db.commit(); db.refresh(record)
    assert record.first_seen == discovered and results[0]["explanation"]["source_update"]
    audit = db.scalar(select(Audit).where(Audit.kind == "vacancy_updated"))
    assert audit.detail["changes"]["salary"] == {"before": None, "after": "USD 90k-100k/year"}
    another = SavedSearch(name="Another direction", resume_id=search.resume_id, filters={"direction": "frontend"})
    db.add(another); db.flush()
    repeated, _ = make_results(db, another, [revised], persist=True)
    db.commit()
    assert repeated[0]["explanation"]["source_update"] == results[0]["explanation"]["source_update"]
    assert len(list(db.scalars(select(Audit).where(Audit.kind == "vacancy_updated")))) == 1


def test_search_policy_validates_budgets_and_round_trips(db):
    install(db)
    app.dependency_overrides[session] = lambda: db
    try:
        client = TestClient(app)
        policy = client.get("/search-policy").json()
        assert policy["initial_days"] == 30 and policy["repeat_days"] == 7
        assert client.put("/search-policy", json={**policy, "source_page_budget": 0}).status_code == 422
        assert client.put("/search-policy", json={**policy, "adjacent_backend_enabled": True}).status_code == 200
        assert db.scalar(select(SavedSearch).where(SavedSearch.name == "Python backend · смежное направление")).enabled
    finally:
        app.dependency_overrides.clear()


def test_authoritative_id_survives_url_change_without_losing_history(db):
    from jobpilot.models import Audit
    search = install(db)
    original = job().model_copy(update={"provider": "ashby", "external_id": "example:123", "published_at": now()})
    make_results(db, search, [original], persist=True); db.commit()
    before = db.scalar(select(VacancyRecord))
    key, discovery = before.id, before.first_seen
    revised = original.model_copy(update={"canonical_url": "https://jobs.ashbyhq.com/example/new-slug", "location": "Remote Europe"})
    make_results(db, search, [revised], persist=True); db.commit(); db.expire_all()
    records = list(db.scalars(select(VacancyRecord)))
    assert len(records) == 1 and records[0].id == key and records[0].first_seen == discovery
    assert db.scalar(select(Audit).where(Audit.kind == "vacancy_updated")).detail["changes"]["canonical_url"]["after"] == revised.canonical_url


def test_only_complete_primary_feed_can_confirm_removed_listing(db):
    from jobpilot.source_lifecycle import missing_listings
    search = install(db)
    original = job().model_copy(update={"provider": "ashby", "external_id": "example:123", "published_at": now()})
    make_results(db, search, [original], persist=True); db.commit()
    sources = list(db.scalars(select(Source)))
    assert missing_listings(db, sources, [], {sources[0].id: {"complete": False}}) == []
    closed = missing_listings(db, sources, [], {sources[0].id: {"complete": True, "checked_at": now().isoformat()}})
    assert len(closed) == 1 and closed[0].verification_status == "not_listed_in_primary_feed"
    assert missing_listings(db, sources, [original], {sources[0].id: {"complete": True}}) == []
    make_results(db, search, closed, persist=True); db.commit()
    assert db.scalar(select(SearchAssessment)).explanation["exclusion_kind"] == "source_closed"


def test_batched_scoring_retains_all_evidence_and_readonly_reevaluation_cannot_send(db, monkeypatch):
    import jobpilot.scoring_pipeline as pipeline
    from jobpilot.notifications import release_selection_notifications
    from jobpilot.models import SearchNotification
    search = install(db)
    monkeypatch.setattr(pipeline, "BATCH_SIZE", 2)
    monkeypatch.setattr(pipeline, "SNAPSHOT_LIMIT", 3)
    jobs = [job().model_copy(update={"external_id": str(i), "canonical_url": f"https://example.org/jobs/{i}", "published_at": now()}) for i in range(7)]
    progress = []
    result = pipeline.score_batches(db, search, jobs, at=now(), window_days=30, notifications_allowed=False,
        progress=lambda done, total: progress.append((done, total)))
    assert result["count"] == 7 and len(result["results"]) == 3 and progress[-1] == (7, 7)
    assert len(list(db.scalars(select(SearchAssessment)))) == 7
    assert release_selection_notifications(db, enqueue_without_credentials=True) == 0
    assert list(db.scalars(select(SearchNotification))) == []


def test_changed_source_invalidates_prepared_submission(db, monkeypatch):
    from jobpilot.automation import policy_check
    from jobpilot.services import job_values
    from jobpilot.domain import Profile
    from jobpilot.models import Application, Control, Job
    from jobpilot.answers import NeedsAttention
    import pytest
    search = install(db)
    vacancy = job().model_copy(update={"provider": "ashby", "external_id": "example:123", "canonical_url": "https://jobs.ashbyhq.com/example/123", "published_at": now()})
    make_results(db, search, [vacancy], persist=True); db.commit()
    source = db.scalar(select(Source))
    row = Job(source_id=source.id, **job_values(vacancy))
    db.add(row); db.flush()
    app = Application(job_id=row.id, state="AWAITING_APPROVAL", progress={"vacancy_revision": "old"})
    db.add(app)
    control = db.get(Control, 1)
    control.enabled, control.authorized_domains = True, ["jobs.ashbyhq.com"]
    with pytest.raises(NeedsAttention, match="Условия вакансии изменились"):
        policy_check(db, app, row, Profile(full_name="Example", email="e@example.org"), submitting=True)


def test_notifications_wait_for_cycle_and_use_one_whole_winning_resume(db):
    from jobpilot.models import SearchNotification
    from jobpilot.notifications import release_selection_notifications
    from jobpilot.top_vacancies import save_top_vacancies
    search = install(db)
    other_resume = Resume(filename="other.txt", variant="frontend", storage_key="other.txt", sha256="e" * 64)
    db.add(other_resume); db.flush()
    other = SavedSearch(name="Other CV", resume_id=other_resume.id, filters={}, status="queued")
    db.add(other); db.flush()
    common = {**job().model_dump(mode="json"), "published_at": now().isoformat(), "eligibility": "eligible", "pool": "active"}
    def assessment(points):
        return {"score_min": points, "score_max": points, "category": "promising", "scoring_version": "matching-v3.2",
                "title_match": {"version": TITLE_VERSION, "status": "matched", "resume_roles": ["fullstack"]},
                "recommendable": True, "potential_match": True, "resume_filename": f"{points}.txt"}
    save_top_vacancies(db, search, [{**common, "score": 70, "explanation": assessment(70)}])
    db.commit()
    assert release_selection_notifications(db, enqueue_without_credentials=True) == 0
    save_top_vacancies(db, other, [{**common, "score": 79, "explanation": assessment(79)}])
    other.status = "complete"; db.flush()
    assert release_selection_notifications(db, enqueue_without_credentials=True) == 1
    assert release_selection_notifications(db, enqueue_without_credentials=True) == 0
    notifications = list(db.scalars(select(SearchNotification)))
    assert len(notifications) == 1 and notifications[0].search_id == other.id
    assert "79/100" in notifications[0].message


def test_large_archive_reevaluation_returns_202_and_uses_existing_worker_queue(db):
    from types import SimpleNamespace
    from unittest.mock import Mock
    search = install(db)
    entries = []
    for i in range(501):
        key = hashlib.sha256(str(i).encode()).hexdigest()
        db.add(VacancyRecord(id=key, data=job().model_dump(mode="json"), content_hash=key, first_seen=now(), last_seen=now()))
        entries.append(SearchAssessment(search_id=search.id, vacancy_id=key, resume_id=search.resume_id,
            category="clarify", pool="active", score_min=0, score_max=100, explanation={}, evaluated_at=now()))
    db.flush(); db.add_all(entries); db.commit()
    executor = Mock()
    app.state.search_runtime = SimpleNamespace(executor=executor)
    app.dependency_overrides[session] = lambda: db
    try:
        response = TestClient(app).post(f"/searches/{search.id}/reevaluate")
        assert response.status_code == 202 and response.json()["external_actions"] == 0
        assert executor.submit.call_count == 1
        db.refresh(search)
        assert search.status == "queued" and search.progress["operation"] == "reevaluate"
        assert TestClient(app).post(f"/searches/{search.id}/reevaluate").status_code == 409
    finally:
        app.dependency_overrides.clear()
        del app.state.search_runtime


def test_archiving_search_keeps_evidence_and_prevents_relaunch(db):
    search = install(db)
    make_results(db, search, [job()], persist=True); db.commit()
    app.dependency_overrides[session] = lambda: db
    try:
        client = TestClient(app)
        assert client.delete(f"/searches/{search.id}").status_code == 200
        assert client.get("/searches").json() == []
        assert client.get(f"/searches/{search.id}/assessments").json()["total"] == 1
        assert client.post(f"/searches/{search.id}/run").status_code == 409
        assert client.post(f"/searches/{search.id}/reevaluate").status_code == 409
    finally:
        app.dependency_overrides.clear()
