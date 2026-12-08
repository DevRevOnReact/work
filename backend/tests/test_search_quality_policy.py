"""Regressions for irrelevant live roles and omitted, verified Himalayas listings."""
from datetime import timedelta

import httpx
import pytest

from jobpilot.config import settings
from jobpilot.domain import Profile, evaluate
from jobpilot.models import now
from jobpilot.sources import ArbeitnowSource
from jobpilot.title_match import match_title
from jobpilot.top_vacancies import publication, qualifies, save_top_vacancies, top_rows
from jobpilot.notifications import enqueue_top_telegram
from test_matching_v3 import job, profile
from test_notifications import job as notification_job, search


@pytest.mark.parametrize("title", ["Senior Data Scientist, Platform", "Analytics Engineer", "Data Engineer", "Research Scientist", "Applied Scientists — Machine Learning, Remote Contract"])
def test_applied_ai_ml_headline_does_not_admit_other_data_professions(title):
    candidate = Profile(active_resume_id="r", resume_text="Jane Doe\nAI/ML Engineer | Applied AI, Python, LLM Systems")
    assert match_title(title, candidate)["status"] == "mismatch"
    assert match_title("Applied AI Engineer", candidate)["status"] == "matched"
    assert match_title("Machine Learning Engineer", candidate)["status"] == "matched"


@pytest.mark.parametrize("location", ["Remote - USA", "Bengaluru", "France, Paris; United Kingdom, London", "Remote Europe"])
def test_unclear_or_wrong_remote_geography_never_becomes_a_recommendation(location):
    result = evaluate(job(location=location), profile())
    assert not result["recommendable"] and not result["potential_match"]
    assert not result["recommendation_gate"]["work_access"]


def test_non_core_points_cannot_compensate_for_wrong_stack():
    result = evaluate(job("Angular and Java required. Build forms and API integrations. English B2."), profile())
    assert result["score_min"] >= 60  # Most unrelated criteria can still have points.
    assert not result["recommendation_gate"]["core_fit"] and not result["recommendable"]


def test_confirmed_remote_role_with_real_core_evidence_remains_recommendable():
    result = evaluate(job(), profile())
    assert result["recommendable"] and result["recommendation_gate"]["core_fit"]
    assert result["recommendation_gate"]["work_access"] and result["recommendation_gate"]["primary_stack_coverage"] == 1


def test_generic_software_title_does_not_hide_an_unrelated_specialized_stack():
    result = evaluate(job("5 years NetSuite and SuiteScript development. React and Python. Build forms and API integrations."), profile())
    assert not result["recommendable"]
    assert "NetSuite" in result["recommendation_gate"]["unsupported_specialization"]


def test_auxiliary_tool_gap_does_not_erase_supported_primary_implementation_stack():
    result = evaluate(job("React TypeScript and Python required. Tailwind CSS experience. Build forms and API integrations."), profile())
    assert result["recommendation_gate"]["primary_stack_coverage"] == 1
    assert result["recommendable"] and "CSS" in result["missing_skills"]


def test_unsupported_language_is_not_treated_as_absence_of_mandatory_requirements():
    text = ("Estamos construyendo una plataforma para los clientes con las mejores herramientas. "
            "La experiencia y el desarrollo de los proyectos para nuestro equipo son importantes. "
            "React TypeScript Python. APIs, forms and components.")
    result = evaluate(job(text), profile())
    assert not result["description_quality"]["supported_language"]
    assert not result["description_quality"]["complete"] and not result["recommendable"]


def test_explicit_frontend_title_keeps_its_direction_despite_incidental_api_backend_terms():
    candidate = profile().model_copy(update={"search_direction": "frontend"})
    result = evaluate(job("React TypeScript and Python required. Build forms and API integrations.", title="React Developer"), candidate)
    assert next(c for c in result["criteria"] if c["key"] == "role")["score_min"] == 10


@pytest.mark.parametrize("description", [
    "React TypeScript Python. Build forms and API integrations for an AI training project. Compensation is output-based, paid per task.",
    "Build APIs and React forms. React TypeScript Python required. Your tasks train AI coding models. Pay per task that passes review.",
])
def test_piecework_ai_training_is_not_a_long_term_engineering_contract(description):
    candidate = profile().model_copy(update={"resume_text": profile().resume_text.replace("Remote | B2B", "Remote | Long-term B2B contracts")})
    result = evaluate(job(description), candidate)
    assert not result["recommendable"] and not result["recommendation_gate"]["engagement_fit"]


def test_building_real_ai_products_is_distinct_from_per_task_training_gigs():
    candidate = profile().model_copy(update={"resume_text": profile().resume_text.replace("Remote | B2B", "Remote | Long-term B2B contracts")})
    result = evaluate(job("React TypeScript Python required. Build forms and API integrations for an AI product. Evaluate model reliability."), candidate)
    assert result["recommendable"] and result["recommendation_gate"]["engagement_fit"]


def test_using_ai_coding_tools_does_not_move_python_react_role_into_ai_search():
    listing = job("Python React TypeScript required. Build forms and API integrations. Use AI coding tools.",
                  title="Senior Software Engineer, Python/React, AI-assisted development")
    fullstack = evaluate(listing, profile(search_direction="fullstack"))
    ai = evaluate(listing, profile(search_direction="applied_ai"))
    assert fullstack["breakdown"]["role"] == 10
    assert ai["breakdown"]["role"] == 7


def test_plural_apis_are_real_task_evidence_not_a_missing_capability():
    from jobpilot.candidate_evidence import extract_evidence
    text = "Full-Stack Engineer\nBuilt Python APIs with Flask and PostgreSQL."
    evidence = extract_evidence(text, "fixture.txt")
    assert evidence["tasks"]["api"][0]["kind"] == "project_task"
    result = evaluate(job("Python required. Build APIs.", title="Python Backend Engineer"), profile(text=text))
    assert "api" in next(c for c in result["criteria"] if c["key"] == "responsibilities")["reason"]
    assert result["breakdown"]["responsibilities"] == 10


def test_legacy_himalayas_publication_snapshot_still_requires_an_open_detail_check():
    candidate = {**notification_job(), "provider": "himalayas", "published_at": now().isoformat()}
    assert not qualifies(candidate)


def test_closed_source_suppresses_a_legacy_top_card_without_source_revision(db):
    from jobpilot.assessment_store import record_id
    from jobpilot.models import VacancyRecord
    saved = search(db)
    candidate = notification_job()
    assert not candidate["explanation"].get("source_revision")
    save_top_vacancies(db, saved, [candidate]); db.flush()
    db.add(VacancyRecord(id=record_id(candidate),data={**candidate,"verification_status":"closed"},content_hash="f"*64))
    db.flush()
    assert not top_rows(db)


def test_agentic_software_role_is_ai_even_when_it_uses_react_and_typescript():
    frontend = Profile(active_resume_id="r",resume_text="Jane Doe\nSenior Frontend Engineer\nBuilt React editors and TypeScript interfaces.")
    ai = Profile(active_resume_id="a",resume_text="Jane Doe\nApplied AI Engineer | LLM Systems\nBuilt agent systems.")
    title = "Senior Agentic Software Engineer | Example"
    assert match_title(title,frontend)["status"] == "mismatch"
    assert match_title(title,ai)["status"] == "matched"
    result=evaluate(job("React TypeScript required. Build editor interfaces and agent orchestration.",title=title),frontend)
    assert not result["recommendable"] and not result["potential_match"]


def test_senior_headline_does_not_establish_staff_level():
    candidate = profile().model_copy(update={"resume_text": "Senior Full-Stack Engineer\n" + profile().resume_text})
    result = evaluate(job(title="Staff Software Engineer"), candidate)
    assert not result["recommendation_gate"]["core_fit"] and not result["recommendable"]


def test_known_board_move_keeps_history_and_respects_existing_disabled_replacement(db):
    from sqlalchemy import select
    from jobpilot.models import Candidate, Source
    from jobpilot.scoring_refresh import refresh_search_scoring
    old = Source(provider="greenhouse", board="getyourguide", company="GetYourGuide", enabled=True)
    new = Source(provider="ashby", board="getyourguide", company="GetYourGuide", enabled=False)
    db.add_all([old, new]); db.flush()
    candidate = db.get(Candidate, 1)
    candidate.facts = {**candidate.facts, "search_scoring_version": "matching-v3.1"}
    refresh_search_scoring(db, candidate)
    assert not old.enabled and not new.enabled
    assert len(list(db.scalars(select(Source).where(Source.board == "getyourguide")))) == 2


def test_verified_himalayas_without_publication_can_reach_top_and_outbox_without_a_fake_date(db):
    saved = search(db)
    candidate = {**notification_job(), "provider": "himalayas", "published_at": None, "publication_kind": "updated",
        "updated_at": (now()-timedelta(days=40)).isoformat(), "discovered_at": now().isoformat(), "pool": "unknown_date",
        "expires_at": (now()+timedelta(days=1)).isoformat(), "verification_status": "source_confirmed"}
    candidate["explanation"] = {**candidate["explanation"], "scoring_version": "matching-v3.2", "category": "promising",
                                "score_min": 80, "score_max": 80, "potential_match": True, "recommendable": True}
    assert qualifies(candidate)
    save_top_vacancies(db, saved, [candidate]); db.flush()
    assert top_rows(db)[0].data["published_at"] is None
    assert enqueue_top_telegram(db, saved.id, [candidate], enqueue_without_credentials=True) == 1
    assert not qualifies({**candidate, "verification_status": "verification_budget"})
    assert not qualifies({**candidate, "discovered_at": (now()-timedelta(days=31)).isoformat()})
    assert not qualifies({**candidate, "expires_at": (now()-timedelta(seconds=1)).isoformat()})


@pytest.mark.asyncio
async def test_arbeitnow_rate_limit_keeps_completed_pages_and_shares_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "data_dir", tmp_path)
    monkeypatch.setattr(ArbeitnowSource, "REQUEST_INTERVAL", 0)
    calls = []
    def respond(request):
        calls.append(str(request.url))
        if len(calls) > 1:
            return httpx.Response(429)
        return httpx.Response(200, json={"data": [{"slug": "react", "url": "https://www.arbeitnow.com/jobs/react",
            "company_name": "Example", "title": "Frontend Engineer", "remote": True, "description": "React forms",
            "created_at": int(now().timestamp())}], "links": {"next": "https://www.arbeitnow.com/api/job-board-api?page=2"}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = ArbeitnowSource(client)
        assert len(await adapter.fetch("all", "Arbeitnow")) == 1
        assert not adapter.diagnostics["complete"] and adapter.diagnostics["stops"][-1]["reason"] == "rate_limited"
        second = ArbeitnowSource(client)
        assert len(await second.fetch("all", "Arbeitnow")) == 1
        assert second.diagnostics["cached"] and len(calls) == 2


def test_full_search_verifies_undated_match_and_reports_the_final_top_count(db, monkeypatch):
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker
    from jobpilot import search_runner
    from jobpilot.models import Source, SavedSearch
    from test_assessment_pipeline import install
    saved = install(db)
    db.add(Source(provider="himalayas", board="remote", company="Himalayas")); db.commit()
    listing = job().model_copy(update={"provider": "himalayas", "published_at": None,
        "canonical_url": "https://himalayas.app/companies/example/jobs/fullstack",
        "remote_countries": [], "expires_at": now()+timedelta(days=1), "verification_status": "unverified"})
    class Adapter:
        def __init__(self, client): pass
        async def fetch(self, *args, **kwargs): return [listing]
    def verified(rows):
        return [listing.model_copy(update={"verification_status": "source_confirmed", "verified_at": now(),
                                         "discovered_at": publication(rows[0]["discovered_at"])})], []
    monkeypatch.setattr(search_runner, "verify_himalayas", verified)
    search_runner.run_saved_search(saved.id, sessionmaker(db.bind, expire_on_commit=False), {"himalayas": Adapter}, False)
    db.expire_all()
    current = db.get(SavedSearch, saved.id)
    assert current.status == "complete", current.errors
    assert current.progress["top_matched"] == 1 and len(top_rows(db)) == 1
    assert top_rows(db)[0].data["published_at"] is None
