from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from jobpilot.domain import Profile
from jobpilot.linkedin_source import LinkedInSource
from jobpilot.models import SavedSearch, Source
from jobpilot.search_policy import SearchPolicy
from jobpilot.search_runner import run_saved_search
from jobpilot.search_setup import ensure_discovery_sources
from jobpilot.search_setup import resume_filters
from jobpilot.models import Resume
from jobpilot.title_match import match_title
from test_assessment_pipeline import install
from test_matching_v3 import CV, job


AT = datetime(2026, 12, 10, 12, tzinfo=UTC)
DESCRIPTION = job().description


def detail(*, label="2 hours ago", date=""):
    time = f'<time datetime="{date}"></time>' if date else f'<span class="posted-time-ago__text">{label}</span>'
    return f'''<div class="top-card-layout__entity-info"><h2 class="top-card-layout__title">Frontend Engineer</h2>
        <a class="topcard__org-name-link">Example</a><span class="topcard__flavor--bullet">Remote Worldwide</span>
        {time}</div><div class="show-more-less-html__markup">{DESCRIPTION}</div>'''


def card(identity="123456", title="Frontend Engineer"):
    return f'''<div class="base-card"><a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/{identity}?trackingId=x"></a>
        <h3 class="base-search-card__title">{title}</h3></div>'''


def test_direction_restricts_a_broader_resume_and_contact_block_does_not_hide_headline():
    profile = Profile(resume_text=CV, search_direction="frontend")
    assert match_title("Python Backend Engineer", profile)["status"] == "mismatch"
    assert match_title("Frontend Engineer", profile)["status"] == "matched"
    assert match_title("Support Engineer", profile)["status"] == "mismatch"
    profile = Profile(resume_text="Jane Doe\nemail@example.org\nhttps://example.org\nBatumi\nSenior Frontend Engineer\nReact TypeScript")
    assert match_title("React Developer", profile)["status"] == "matched"
    assert match_title("Backend Engineer", profile)["status"] == "mismatch"


def test_queries_follow_each_cv_and_keep_custom_queries():
    policy = SearchPolicy(queries={"frontend": ["custom web engineer"], "applied_ai": ["custom ai engineer"]})
    front = Profile(resume_text="Frontend Engineer\nSkills\nVue, PixiJS, TypeScript\nBuilt Vue editors with PixiJS.")
    ai = Profile(resume_text="Applied AI Engineer\nSkills\nPython, RAG, LLM\nBuilt RAG systems with Python.")
    front_queries = {row["query"] for row in policy.plan_for_profile(front)}
    ai_queries = {row["query"] for row in policy.plan_for_profile(ai)}
    assert {"Vue developer", "PixiJS developer", "custom web engineer"} <= front_queries
    assert {"Python engineer", "RAG engineer", "custom ai engineer"} <= ai_queries
    assert "custom ai engineer" not in front_queries and "Vue developer" not in ai_queries


def test_frontend_cv_with_llm_skills_keeps_its_headline_direction():
    text = "Senior Frontend Engineer\nSkills\nReact, Vue, TypeScript, Python, LLM\nBuilt LLM integrations in Vue."
    filters = resume_filters(Resume(filename="ai-projects.txt", variant="frontend"), {"text": text})
    assert filters.direction == "frontend"
    assert all(row["direction"] == "frontend" for row in SearchPolicy().plan_for_profile(Profile(resume_text=text)))


@pytest.mark.parametrize("title", ["Founding Engineer", "Software Development Engineer"])
def test_related_generic_engineering_titles_can_reach_content_scoring(title):
    assert match_title(title, Profile(resume_text=CV))["status"] == "matched"


def test_new_sources_connect_once_and_keep_disabled_preferences(db):
    source = Source(provider="linkedin", board="public", company="LinkedIn", enabled=False)
    db.add(source); db.flush()
    ensure_discovery_sources(db); ensure_discovery_sources(db)
    assert len(list(db.scalars(select(Source).where(Source.provider == "linkedin")))) == 1
    assert not source.enabled
    assert db.scalar(select(Source).where(Source.provider == "himalayas"))


def test_refresh_corrects_untouched_automatic_direction_but_keeps_custom_filters(db):
    from jobpilot.models import Candidate
    from jobpilot.scoring_refresh import refresh_search_scoring
    from jobpilot.searches import SearchFilters
    search = install(db)
    search.name = "cv · основной поиск"
    search.filters = SearchFilters(direction="applied_ai", skills_mode="any", work_mode="remote", posted_days=30).model_dump()
    custom = SavedSearch(name="other · основной поиск", resume_id=search.resume_id,
        filters={**search.filters, "keywords": "custom phrase"})
    db.add(custom); db.flush()
    candidate = db.get(Candidate, 1)
    candidate.facts = {**candidate.facts, "search_scoring_version": "matching-v3.2.3"}
    refresh_search_scoring(db, candidate)
    assert search.filters["direction"] == "fullstack"
    assert custom.filters["direction"] == "applied_ai" and custom.filters["keywords"] == "custom phrase"


def test_linkedin_live_detail_uses_its_own_date_and_preserves_relative_evidence():
    value = LinkedInSource.parse_detail(detail(), "https://www.linkedin.com/jobs/view/123456", AT)
    assert value.published_at == AT - timedelta(hours=3, minutes=5)
    assert value.publication_label == "2 hours ago" and value.date_evidence.endswith("2 hours ago")
    assert value.verification_status == "public_page_checked" and value.description_complete
    absolute = LinkedInSource.parse_detail(detail(date="2026-12-09T10:00:00Z"), value.canonical_url, AT)
    assert absolute.published_at == datetime(2026, 12, 9, 10, tzinfo=UTC)
    for html in [detail(label=""), '<div>Sign in to continue</div>', detail(date="2026-12-11T10:00:00Z")]:
        with pytest.raises(ValueError):
            LinkedInSource.parse_detail(html, value.canonical_url, AT)


def test_linkedin_related_job_dates_cannot_establish_publication_freshness():
    related = '<div class="base-card"><time datetime="2026-12-10T11:00:00Z">1 hour ago</time></div>'
    url = "https://www.linkedin.com/jobs/view/123456"
    value = LinkedInSource.parse_detail(related + detail(), url, AT)
    assert value.published_at == AT - timedelta(hours=3, minutes=5)
    with pytest.raises(ValueError):
        LinkedInSource.parse_detail(related + detail(label=""), url, AT)


@pytest.mark.asyncio
async def test_linkedin_search_verifies_details_filters_roles_and_respects_budgets(monkeypatch):
    monkeypatch.setattr(LinkedInSource, "REQUEST_INTERVAL", 0)
    calls = []
    def respond(request):
        calls.append(request)
        if "/search" in request.url.path:
            assert request.url.params["f_WT"] == "2" and request.url.params["f_TPR"] == "r604800"
            return httpx.Response(200, text=card() + card("234567", "Support Engineer") + card("345678"))
        return httpx.Response(200, text=detail())
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = LinkedInSource(client)
        adapter.search_plan = [{"direction": "frontend", "query": "Vue developer", "country": ""}]
        adapter.profile = Profile(resume_text=CV, search_direction="frontend")
        adapter.work_mode = "remote"; adapter.posted_days = 7
        adapter.per_query_pages = 1; adapter.request_budget = 3
        jobs = await adapter.fetch("public", "LinkedIn")
    assert len(jobs) == 2 and len(calls) == 3
    assert not any("234567" in str(request.url) for request in calls)
    assert adapter.diagnostics["complete"] is False


@pytest.mark.parametrize("status", [302, 403, 429, 999])
@pytest.mark.asyncio
async def test_linkedin_access_failure_is_explicit_and_not_retried(monkeypatch, status):
    monkeypatch.setattr(LinkedInSource, "REQUEST_INTERVAL", 0)
    monkeypatch.setattr(LinkedInSource, "_blocked_until", 0)
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(status, headers={"Location": "https://www.linkedin.com/login"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises((ValueError, httpx.HTTPStatusError)):
            await LinkedInSource(client).fetch("public", "LinkedIn")
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_linkedin_throttle_is_shared_by_searches_for_other_resumes(monkeypatch):
    monkeypatch.setattr(LinkedInSource, "_blocked_until", 0)
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": "1800"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            await LinkedInSource(client).page("https://www.linkedin.com/jobs/search")
        other = LinkedInSource(client)
        with pytest.raises(ValueError, match="пауза"):
            await other.page("https://www.linkedin.com/jobs/search")
        assert other.diagnostics["retry_after_seconds"] >= 1799
    assert len(calls) == 1


def test_linkedin_runs_for_company_filter_and_failure_keeps_other_providers(db):
    search = install(db)
    search.filters = {"direction": "frontend", "company": "Example"}
    db.add(Source(provider="linkedin", company="LinkedIn", board="public")); db.commit()
    plans = []
    class Feed:
        def __init__(self, client): pass
        async def fetch(self, *args):
            plans.append(self.search_plan)
            return [job().model_copy(update={"provider": "ashby"})]
    class Blocked(Feed):
        async def fetch(self, *args):
            plans.append(self.search_plan)
            raise ValueError("LinkedIn: временно недоступен")
    run_saved_search(search.id, sessionmaker(db.bind, expire_on_commit=False), {"ashby": Feed, "linkedin": Blocked}, False)
    db.refresh(search)
    assert search.status == "complete" and search.result_count == 1
    assert any("LinkedIn" in error for error in search.errors) and len(plans) == 2
    assert all(row["direction"] == "frontend" for plan in plans for row in plan)
    assert search.progress["integrations"]["linkedin"]["automatic_discovery"]


def test_empty_run_rotates_limited_discovery_and_keeps_user_titles():
    from jobpilot.search_runner import discovery_plan
    base = [{"direction": "frontend", "query": q, "country": "DE"} for q in ["React", "Angular", "Vue"]]
    first, offset = discovery_plan(base, "Web Developer, React", {}, 2)
    assert [q["query"] for q in first[:2]] == ["web developer", "react"]
    second, offset = discovery_plan(base, "Web Developer, React", {"matched": 0, "query_offset": offset}, 2)
    assert [q["query"] for q in second[:2]] == ["Angular", "Vue"]
    assert discovery_plan(base, "Web Developer, React", {"matched": 1}, 2) == (first, 0)
    assert discovery_plan([], "React", {}, 2) == ([], 0)


@pytest.mark.parametrize(("title", "requested", "direction"), [
    ("Senior Front‑End Engineer", "Frontend Engineer", "frontend"),
    ("React.js Developer", "React developer", "frontend"),
    ("VueJS Developer", "Vue.js", "frontend"),
    ("Python-разработчик", "Python", "backend"),
    ("Full Stack Developer", "Full-stack", "fullstack"),
    ("Node JS Engineer", "Node.js", "backend"),
])
def test_equivalent_title_spellings_pass_filter_and_role_checks(title, requested, direction):
    from jobpilot.searches import matches, SearchFilters
    assert matches(job(title=title), SearchFilters(title=requested, keywords="React, TypeScript"))
    assert match_title(title, Profile(resume_text=CV, search_direction=direction))["status"] == "matched"
    assert not matches(job(title="JavaScript Engineer"), SearchFilters(title="Java"))


@pytest.mark.asyncio
async def test_linkedin_details_reach_later_queries_and_respect_title_filter(monkeypatch):
    monkeypatch.setattr(LinkedInSource, "REQUEST_INTERVAL", 0)
    monkeypatch.setattr(LinkedInSource, "_blocked_until", 0)
    def respond(request):
        if "/search" in request.url.path:
            if request.url.params["keywords"] == "first":
                return httpx.Response(200, text=card("111111", "Software Engineer") + card("222222") + card("333333") + card("444444") + card("555555"))
            return httpx.Response(200, text=card("666666"))
        return httpx.Response(200, text=detail())
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        source = LinkedInSource(client)
        source.search_plan = [{"direction": "frontend", "query": query, "country": ""} for query in ("first", "second")]
        source.title_filter = "Front End"
        source.per_query_pages = 1
        source.request_budget = 6
        jobs = await source.fetch("public", "LinkedIn")
    assert [j.external_id for j in jobs] == ["222222", "666666", "333333", "444444"]
    assert source.diagnostics["requests"] == 6


@pytest.mark.asyncio
async def test_later_linkedin_throttle_keeps_verified_jobs_and_stops_immediately(monkeypatch):
    monkeypatch.setattr(LinkedInSource, "REQUEST_INTERVAL", 0)
    monkeypatch.setattr(LinkedInSource, "_blocked_until", 0)
    calls = []
    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, text=card() + card("345678"))
        if len(calls) == 2:
            return httpx.Response(200, text=detail())
        return httpx.Response(429)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        source = LinkedInSource(client)
        jobs = await source.fetch("public", "LinkedIn")
    assert [j.external_id for j in jobs] == ["123456"]
    assert len(calls) == 3 and not source.diagnostics["complete"]
    assert source.diagnostics["stops"][-1]["reason"] == "search_unavailable"


def test_linkedin_keeps_selected_direction_when_himalayas_is_enabled(db):
    search = install(db)
    search.filters = {"direction": "frontend"}
    db.add_all([Source(provider=p, company=p, board=p) for p in ("linkedin", "himalayas")])
    db.commit()
    directions = []
    class Feed:
        def __init__(self, client): pass
        async def fetch(self, board, company):
            if board == "linkedin":
                directions.append(self.profile.search_direction)
            return []
    run_saved_search(search.id, sessionmaker(db.bind, expire_on_commit=False),
                     {key: Feed for key in ("ashby", "linkedin", "himalayas")}, False)
    assert directions == ["frontend"]
