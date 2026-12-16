from datetime import timedelta

from fastapi.testclient import TestClient

from jobpilot.api import app
from jobpilot.db import session
from jobpilot.models import Candidate, SavedSearch, now
from jobpilot.search_results import combined_results
from jobpilot.searches import make_results
from test_assessment_pipeline import install
from test_matching_v3 import job
from test_saved_searches import setup_resumes


def test_combined_paginates_deduplicates_and_keeps_the_winning_resume(db):
    first, second = setup_resumes(db)
    def row(key, score, **values):
        return {"canonical_url": "https://example.org/jobs/" + key, "company": "Example", "title": "Software Engineer",
                "provider": "ashby", "external_id": key, "score": score, "explanation": {"score_min": score},
                "published_at": now().isoformat(), **values}
    a = SavedSearch(name="A", resume_id=first.id, status="complete", result_count=2, results=[row("1", 70), row("2", 72)])
    b = SavedSearch(name="B", resume_id=second.id, status="running", result_count=2, results=[row("1", 90), row("3", 84)])
    c = SavedSearch(name="C", resume_id=first.id, status="archived", result_count=1, results=[row("4", 100)])
    d = SavedSearch(name="D", resume_id=first.id, status="complete", result_count=3, filters={"posted_days": 7},
                    results=[row("5", 94, published_at=(now() - timedelta(days=15)).isoformat()),
                             row("6", 99, eligibility="rejected"), row("7", 95, expires_at=(now() - timedelta(hours=1)).isoformat())])
    db.add_all([a, b, c, d]); db.commit()
    app.dependency_overrides[session] = lambda: db
    try:
        client = TestClient(app)
        result = client.get("/searches/combined?limit=2").json()
        assert result["total"] == result["matched"] == 3
        assert [j["score"] for j in result["items"]] == [90, 84]
        assert result["items"][0]["resume_id"] == second.id and result["items"][0]["search_id"] == b.id
        assert client.get("/searches/combined?offset=2").json()["items"][0]["score"] == 72
        assert client.get("/searches/combined?limit=1000").status_code == 422
        candidate = db.get(Candidate, 1)
        records = dict(candidate.facts["resumes"])
        records[second.id] = {**records[second.id], "search_retired": True}
        candidate.facts = {**candidate.facts, "resumes": records}
        db.commit()
        assert [j["score"] for j in client.get("/searches/combined").json()["items"]] == [72, 70]
    finally:
        app.dependency_overrides.clear()


def test_unconfirmed_access_view_never_relaxes_recommendations_or_shows_rejected_jobs(db):
    search = install(db)
    search.started_at = now() - timedelta(seconds=1)
    search.status = "complete"
    def listing(key, **args):
        return job(**args).model_copy(update={"canonical_url": "https://example.org/jobs/" + key,
                                              "external_id": key, "published_at": now()})
    listings = [listing("1", location="Remote"), listing("2", title="Customer Success Manager"),
                listing("3", description="React and TypeScript required. Build forms. Must reside in Germany."),
                listing("4", description="Angular and Java required. Build forms and API integrations.", location="Remote")]
    counts = {}
    search.results, search.result_count = make_results(db, search, listings, at=now(), persist=True,
                                                       window_days=30, diagnostics=counts)
    db.commit()
    assert counts["unconfirmed_access"] == 1 and counts["title_mismatch"] == 1
    assert not search.results and not combined_results(db, 0, 20, False)["items"]
    result = combined_results(db, 0, 20, True)
    assert result["review"] == 1 and result["items"][0]["external_id"] == "1"
    assert result["items"][0]["explanation"]["recommendable"] is False
    search.filters = {"eligibility": "eligible"}
    db.commit()
    assert combined_results(db, 0, 20, True)["review"] == 0
    search.filters = {}
    search.started_at = now()
    db.commit()
    assert combined_results(db, 0, 20, True)["review"] == 0
