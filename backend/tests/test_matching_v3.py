from datetime import UTC, datetime

import httpx
import pytest

from jobpilot.candidate_evidence import extract_evidence
from jobpilot.domain import JobInput, Profile, evaluate
from jobpilot.matching import evaluate_directions
from jobpilot.requirements import extract_requirements
from jobpilot.score_rules import ranking_key
from jobpilot.sources import HimalayasSource
from jobpilot.vacancy_identity import same_vacancy

AT = datetime(2026, 11, 29, tzinfo=UTC)
CV = """Senior Full-Stack Engineer
Batumi, Georgia | Remote | B2B
5+ years of software engineering experience.
Skills
React, TypeScript, Python, FastAPI, PostgreSQL, Docker
Experience
Example | Software Engineer
Jan 2021 - Dec 2023
Built React components, forms, API integrations and authentication with TypeScript.
Second | Software Engineer
Jan 2023 - Present
Implemented Python APIs with FastAPI and PostgreSQL. Built SaaS payment flows.
Implemented tests, caching, monitoring, deployments and background processing.
Owned features end to end, mentored developers and conducted code reviews.
Languages
English B2
"""
COMPLETE_CONTEXT = (" The employer has provided the complete description of the position. The hiring team will discuss "
                    "practical details during interviews. Interested candidates can contact the hiring team for "
                    "further information about this opportunity. Applicants may ask questions before deciding whether to proceed. Long-term B2B contracts are supported.")


def profile(text=CV, **values):
    return Profile(active_resume_id="r", resume_text=text, resume_filename="cv.txt", location="Batumi, Georgia",
                   languages={"English": "B2"}, **values)


def job(description="React and TypeScript required. Build forms and API integrations. English B2.", **values):
    if values.get("description_complete", True):
        description += COMPLETE_CONTEXT
    return JobInput(provider="manual", external_id="1", canonical_url="https://example.org/jobs/1", company="Example",
                    title=values.pop("title", "Software Engineer"), location=values.pop("location", "Remote Worldwide"),
                    description=description, published_at=AT, description_complete=values.pop("description_complete", True), **values)


def row(result, key):
    return next(c for c in result["criteria"] if c["key"] == key)


def test_company_tenure_is_not_candidate_requirement():
    reqs = extract_requirements("Engineer", "Company with 20 years of experience. Requirements: 5 years in software engineering.")
    assert [r["years"] for r in reqs if r["category"] == "experience"] == [5]


def test_general_and_python_tenure_are_separate():
    reqs = extract_requirements("Engineer", "5 years in software engineering, 2 years with Python required.")
    assert {(r["scope"], r["years"]) for r in reqs if r["category"] == "experience"} == {("software", 5), ("Python", 2)}


def test_overlapping_jobs_are_a_union_and_present_uses_runtime_date():
    e = extract_evidence(CV, "cv.txt", AT)
    assert 5.8 < e["experience"]["total_years"] < 6
    assert e["experience"]["method"] == "union_of_employment_intervals"
    assert e["periods"][-1]["end"] == "2026-11-29"


def test_skills_never_invent_commercial_tenure():
    e = extract_evidence("Frontend Engineer\nSkills\nPython React", "cv.txt", AT)
    python = e["skills"]["Python"][0]
    assert python["kind"] == "skills" and python["duration_years"] is None and python["commercial"] is None
    assert e["experience"]["total_years"] is None


def test_or_and_are_distinct_requirements():
    alternatives = extract_requirements("Engineer", "React or Vue required.")
    conjunction = extract_requirements("Engineer", "React and TypeScript required.")
    assert len(alternatives) == 1 and alternatives[0]["combination"] == "or"
    assert len(conjunction) == 2 and all(r["combination"] == "and" for r in conjunction)


def test_preferred_rust_does_not_block_or_reduce_react_match():
    a = evaluate(job("React required. Build forms."), profile(), AT)
    b = evaluate(job("React required. Build forms. Rust preferred."), profile(), AT)
    assert b["recommendable"] and row(a, "stack")["score"] == row(b, "stack")["score"]


def test_fluent_does_not_become_c1():
    result = evaluate(job("React required. Fluent English required. Build forms."), profile(), AT)
    c = row(result, "communication")
    assert c["score_min"] < c["score_max"] and result["recommendable"]
    assert all(r["level"] is None for r in result["requirements"] if r["category"] == "language")


def test_remote_europe_is_unknown_for_georgia():
    r = evaluate(job(location="Remote Europe"), profile(), AT)
    assert r["eligibility"] == "unknown" and r["category"] == "clarify" and not r["recommendable"]


def test_explicit_incompatibility_keeps_source_quote_and_candidate_evidence():
    r = evaluate(job("React required. Must reside in Germany. Build forms."), profile(), AT)
    assert r["category"] == "excluded"
    c = next(c for c in r["constraints"] if c["status"] == "incompatible")
    assert c["required"] and "Must reside in Germany" in c["quote"] and c["candidate_evidence"] == "Batumi, Georgia"


def test_missing_legal_answer_is_unknown_while_explicit_false_can_exclude():
    vacancy = job("React required. Must have work authorization in Germany.")
    assert evaluate(vacancy, profile(), AT)["eligibility"] == "unknown"
    assert evaluate(vacancy, profile(work_authorization={"germany": False}), AT)["eligibility"] == "rejected"


def test_software_tenure_never_becomes_ml_or_python_tenure():
    r = evaluate(job("Python required. 3 years with Python required. Build API integrations."), profile(), AT)
    assert row(r, "experience")["score_min"] < row(r, "experience")["score_max"]
    assert extract_evidence(CV, "cv.txt", AT)["experience"]["direction_years"]["applied_ai"] is None


def test_multi_resume_selection_keeps_one_whole_assessment():
    vacancy = job("React and Python required. Build forms and API integrations.")
    profiles = [profile("Frontend Engineer\nSkills\nReact"), profile("Backend Engineer\nSkills\nPython")]
    results = [evaluate(vacancy, p, AT) for p in profiles]
    best = evaluate_directions(vacancy, profiles, AT)
    assert best["criteria"] in [r["criteria"] for r in results]
    assert best["score_min"] == sum(c["score_min"] for c in best["criteria"])


def test_exactly_ten_criteria_with_bounded_uncertainty_and_no_hidden_adjustment():
    r = evaluate(job("React", description_complete=False), profile(), AT)
    assert len(r["criteria"]) == 10 and sum(c["max_score"] for c in r["criteria"]) == 100
    assert 0 <= r["score_min"] < r["score_max"] <= 100
    assert r["score_min"] == sum(c["score_min"] for c in r["criteria"])
    assert r["score_max"] == sum(c["score_max"] for c in r["criteria"])


def test_short_ad_cannot_win_by_optimistic_upper_bound():
    full = evaluate(job(), profile(), AT)
    short = evaluate(job("React", description_complete=False), profile(), AT)
    assert short["category"] == "clarify" and ranking_key(full) < ranking_key(short)


def test_distinct_requisitions_survive_but_mirrors_merge():
    a = {**job().model_dump(mode="json"), "provider": "greenhouse", "external_id": "board:1", "description": "Build a production React application with TypeScript. " * 8}
    b = {**a, "external_id": "board:2", "canonical_url": "https://example.org/jobs/2"}
    assert not same_vacancy(a, b)
    mirror = {**a, "provider": "himalayas", "canonical_url": "https://himalayas.app/companies/a/jobs/b"}
    assert same_vacancy(a, mirror)
    assert not same_vacancy(a, {**mirror, "location": "Remote Canada"})


@pytest.mark.asyncio
async def test_page_budget_is_reported_as_incomplete(tmp_path, monkeypatch):
    from jobpilot.config import settings
    monkeypatch.setattr(settings(), "data_dir", tmp_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"jobs": [{
        "guid": "https://himalayas.app/companies/a/jobs/b", "applicationLink": "https://example.org/apply", "companyName": "A",
        "title": "Engineer", "expiryDate": 4102444800, "pubDate": 1700000000}]}))) as client:
        source = HimalayasSource(client)
        source.page_budget = source.request_budget = source.per_query_pages = 1
        source.search_plan = [{"direction": "frontend", "query": "react", "country": ""}]
        jobs = await source.fetch("remote", "Himalayas")
        assert jobs and jobs[0].published_at is None and jobs[0].updated_at is not None
        assert not source.diagnostics["complete"]
        assert source.diagnostics["stops"][0]["reason"] == "per_query_page_budget"


def test_full_description_with_no_other_requirements_gets_ten_explained():
    r = evaluate(job(), profile(), AT)
    assert row(r, "other")["score"] == 10 and "no additional" in row(r, "other")["reason"]


def test_missing_core_skill_is_visible_and_never_an_automatic_exclusion():
    r = evaluate(job("Angular required. Build forms and API integrations."), profile(), AT)
    assert not r["recommendable"] and r["major_gaps"] and row(r, "stack")["score_max"] == 0
    assert r["category"] == "low"


def test_llm_api_integration_does_not_claim_model_training():
    from jobpilot.task_rules import task_set
    text = "Implemented integration with LLM APIs and structured outputs."
    assert "llm_integration" in task_set(text) and "model_training" not in task_set(text)
    r = evaluate(job("Python required. Training neural models required. Build APIs."), profile(text), AT)
    assert "model_training" in row(r, "responsibilities")["missing"]


def test_explicit_ml_tenure_is_unknown_despite_long_software_experience():
    r = evaluate(job("Python required. 3 years in machine learning required. Build APIs."), profile(), AT)
    assert any(r["scope"] == "machine_learning" for r in r["requirements"])
    assert row(r, "experience")["score_min"] < row(r, "experience")["score_max"]


def test_frontend_does_not_need_unrequested_python_and_unknown_salary_passes():
    p = profile("Senior Frontend Engineer\nBuilt React and TypeScript forms and API integrations.", salary_expectation="USD 90k/year")
    r = evaluate(job(), p, AT)
    assert "Python" not in r["missing_skills"] and not r["blockers"]
    assert next(c for c in r["constraints"] if c["category"] == "salary")["status"] == "unknown"


def test_feedback_does_not_change_ten_criterion_arithmetic():
    from jobpilot.feedback import adjust
    vacancy = job()
    result = evaluate(vacancy, profile(), AT)
    revised = adjust(vacancy, result, {("company", "example")})
    assert revised["score"] == sum(c["score_min"] for c in revised["criteria"])


def test_short_source_cannot_assert_absence_of_other_requirements():
    vacancy = job().model_copy(update={"description": "React", "description_complete": True})
    result = evaluate(vacancy, profile(), AT)
    assert not result["description_quality"]["complete"]
    assert row(result, "other")["score_min"] == 0 and row(result, "other")["score_max"] == 10


def test_all_ten_parameters_can_reach_ten_with_direct_evidence():
    vacancy = job("React, TypeScript and Python required. 5 years of software engineering experience required. "
                  "Build SaaS payment APIs, forms and authentication. English B2 required.")
    vacancy.verification_status = "source_confirmed"
    result = evaluate(vacancy, profile(), AT)
    assert result["score_min"] == result["score_max"] == 100
    assert result["category"] == "priority"
    assert all(c["score_min"] == c["score_max"] == c["max_score"] == 10 for c in result["criteria"])
    ids = [req_id for c in result["criteria"] for req_id in c["requirement_ids"]]
    assert len(ids) == len(set(ids))


def test_location_label_is_not_an_explicit_residency_prohibition():
    result = evaluate(job(location="Remote Germany"), profile(), AT)
    assert result["eligibility"] == "unknown" and not result["recommendable"]


def test_b2b_unknown_is_separate_from_confirmed_employee_only():
    vacancy = job().model_copy(update={"description": "React required. Build forms and APIs. Fully remote worldwide."})
    result = evaluate(vacancy, profile(), AT)
    assert result["eligibility"] == "unknown" and result["recommendable"]
    rejected = evaluate(vacancy.model_copy(update={"description": vacancy.description + " No contractors; employee-only required."}), profile(), AT)
    assert rejected["category"] == "excluded" and rejected["blockers"]


def test_generic_apply_form_does_not_merge_distinct_ats_ids():
    a = {**job().model_dump(mode="json"), "provider": "ashby", "external_id": "board:a", "application_url": "https://example.org/apply"}
    b = {**a, "external_id": "board:b", "canonical_url": "https://example.org/jobs/b"}
    assert not same_vacancy(a, b)


def test_non_software_title_cannot_be_promoted_by_optimistic_unknowns():
    result = evaluate(job("Use React to understand our customers.", title="Customer Support"), profile(), AT)
    assert not result["potential_match"]
