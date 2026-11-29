from datetime import UTC, datetime, timedelta

import httpx
import pytest

from jobpilot.config import settings
from jobpilot.domain import JobInput, Profile, evaluate
from jobpilot.sources import HimalayasSource
from jobpilot.top_vacancies import qualifies

STAMP = int(datetime.now(UTC).timestamp())


def listing(**overrides):
    return {"title": "Frontend React Engineer", "companyName": "Fixture", "guid": "https://himalayas.app/companies/fixture/jobs/react",
            "applicationLink": "https://himalayas.app/companies/fixture/jobs/react?utm_source=api",
            "description": "<p>Build React components.</p>", "locationRestrictions": [], "timezoneRestrictions": [],
            "pubDate": STAMP, "expiryDate": STAMP + 86400, **overrides}


@pytest.mark.asyncio
async def test_himalayas_short_pages_continue_dedupe_expiry_cache_and_attribution(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "data_dir", tmp_path)
    monkeypatch.setattr(HimalayasSource, "QUERIES", ("react",))
    monkeypatch.setattr(HimalayasSource, "REQUEST_INTERVAL", 0)
    seen = []
    def handler(request):
        page = int(request.url.params["page"])
        seen.append(page)
        jobs = [listing()] if page == 1 else [listing(), listing(guid="https://himalayas.app/companies/fixture/jobs/closed", expiryDate=STAMP-1)] if page == 2 else []
        return httpx.Response(200, json={"jobs": jobs})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = HimalayasSource(client)
        adapter.search_plan = [{"direction": "frontend", "query": "react", "country": ""}]
        jobs = await adapter.fetch("remote", "Himalayas")
        assert len(jobs) == 1 and seen == [1, 2, 3]
        job = jobs[0]
        assert job.application_url.endswith("?utm_source=api")
        assert job.canonical_url == listing()["guid"]
        assert job.publication_kind == "updated"
        assert job.published_at is None and job.updated_at == datetime.fromtimestamp(STAMP, UTC)
        assert job.description == "Build React components."
        assert len(await adapter.fetch("remote", "Himalayas")) == 1 and seen == [1, 2, 3]


@pytest.mark.parametrize("countries,offsets,state", [
    ([], [], "eligible"),
    (["Georgia"], [4], "eligible"),
    (["United States"], [], "rejected"),
    ([], [-5, -4], "rejected"),
])
def test_country_and_standard_offset_are_mandatory(countries, offsets, state):
    job = JobInput(provider="himalayas", external_id="x", canonical_url=listing()["guid"], title="Frontend Engineer",
                   company="Fixture", location="Remote · " + (", ".join(countries) if countries else "Worldwide"),
                   description="React components", remote_countries=countries, remote_timezone_offsets=offsets)
    profile = Profile(active_resume_id="fixture", resume_text="Frontend Engineer\nReact components", skills=["React"],
                      location="Georgia", preferred_engagement="")
    assert evaluate(job, profile)["eligibility"] == state


def test_api_expiry_overrides_top_window_even_for_a_saved_snapshot():
    job = {"published_at": datetime.now(UTC).isoformat(), "expires_at": (datetime.now(UTC)-timedelta(seconds=1)).isoformat(),
           "canonical_url": listing()["guid"], "score": 90, "eligibility": "eligible"}
    assert not qualifies(job)


def test_source_metadata_survives_database_round_trip(db):
    from jobpilot.models import Job, Source
    from jobpilot.services import job_input, job_values
    source = Source(provider="himalayas", board="remote", company="Himalayas")
    db.add(source)
    db.flush()
    original = JobInput(provider="himalayas", external_id="fixture", canonical_url=listing()["guid"],
                        application_url=listing()["applicationLink"], title="Engineer", company="Fixture",
                        location="Remote worldwide", description="React", remote_countries=["Georgia"],
                        remote_timezone_offsets=[4], expires_at=datetime.now(UTC)+timedelta(days=1),
                        publication_kind="updated")
    stored = Job(source_id=source.id, **job_values(original))
    db.add(stored)
    db.commit()
    assert job_input(stored).model_dump() == original.model_dump()


def test_detail_check_drops_closed_jobs_and_refreshes_country_restrictions(monkeypatch):
    import time
    from jobpilot import search_runner
    search_runner._himalayas_details.clear()
    original = httpx.Client
    monkeypatch.setattr(time, "sleep", lambda _: None)
    calls = []
    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/closed"):
            return httpx.Response(410)
        return httpx.Response(200, json={"job": listing(locationRestrictions=["United States"])})
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(handler)))
    selected = [HimalayasSource.parse_list([listing()])[0].model_dump(mode="json"),
                HimalayasSource.parse_list([listing(guid="https://himalayas.app/companies/fixture/jobs/closed")])[0].model_dump(mode="json")]
    fresh, errors = search_runner.verify_himalayas(selected)
    assert not errors and len(fresh) == 2 and len(calls) == 2
    assert fresh[1].verification_status == "closed" and fresh[1].expires_at <= datetime.now(UTC)
    profile = Profile(active_resume_id="fixture", resume_text="Frontend Engineer React", skills=["React"], location="Georgia")
    assert evaluate(fresh[0], profile)["eligibility"] == "rejected"
    assert len(search_runner.verify_himalayas(selected)[0]) == 2 and len(calls) == 2
