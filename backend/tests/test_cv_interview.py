"""Interview regressions: keep the task, mechanism and outcome together on every path."""
from io import BytesIO
import json

import httpx
import pytest
from pypdf import PdfReader

from jobpilot.config import settings
from jobpilot.cv_editor import scorecard
from jobpilot.cv_experience import ExperienceEdit, experience_facts, suggest_experience, validate_edits
from jobpilot.cv_pdf import Block, prepare_pdf, render_pdf
from jobpilot.cv_review import interview_issues, review_rewrite
from jobpilot.cv_role import declared_skills, role_plan, role_terms, term_present
from jobpilot.domain import Profile
from test_tailoring import job

SOURCE = """Jane Doe
Frontend Developer
Summary
I build React dashboards and editors for sales teams.
Experience
Current | Engineer
2024 - Present
• Cut duplicate CRM requests by 28% using React Query caching, deduplication and cancellation of stale requests.
• Built a React editor with undo. Draft version checks prevent late responses from overwriting newer edits.
• Applied object-oriented programming to the service layer.
Earlier | Developer
2020 - 2024
• Built a search page with React 17. Used ES6+ features.
• Styled components using Axios.
Technical Skills
React, JavaScript, React Query, TypeScript"""

ROLE = job("Requirements: React 19, TypeScript, Axios, state management, Git, Vite, "
           "Docker, PostgreSQL, Redis, Pydantic, ES6+ and object-oriented programming.",
           "Frontend Developer")


def profile():
    return Profile(resume_text=SOURCE, active_resume_id="selected")


def test_all_final_bullets_checked_without_inventing_mechanisms_or_upgrading_versions():
    p = profile()
    plan = role_plan(p, ROLE)
    blocks, selection, content = prepare_pdf(p, ROLE, plan, [])
    bullets = [b.text for b in blocks if b.kind == "bullet"]
    quality = selection["quality"]
    assert len(bullets) == quality["reviewed_bullets"] == 3
    assert quality["bullet_issues"] == 0 and quality["skills_only_terms"] > 0
    assert any("React 17" in b for b in bullets)
    assert any("deduplication and cancellation" in b for b in bullets)
    assert any("Draft version checks" in b and "undo" in b for b in bullets)
    text = " ".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)
    before_skills, skills = text.split("Technical Skills")
    for term in ("React 19", "Axios", "Redis", "Git", "Vite", "Docker", "ES6+", "Pydantic"):
        assert term not in before_skills and term in skills
    assert "Applied object-oriented programming" not in text
    assert all(term_present(t, skills) for t in role_terms(ROLE))
    assert quality["covered_role_terms"] == len(role_terms(ROLE))
    assert prepare_pdf(p, ROLE, plan, [])[2] == content


@pytest.mark.parametrize("text", [
    "Cut duplicate CRM requests by 28% using React Query caching and Axios.",
    "Cut duplicate CRM requests by 28% using React Query caching.",
    "Cut duplicate CRM requests by 28% using React Query caching, deduplication and cancellation of stale requests. Used ES6+.",
    "Cut duplicate CRM requests by 28% using React Query caching, deduplication and cancellation of stale requests. Adopted NewSDK.",
    "Cut duplicate CRM requests by 28% using React Query caching, deduplication and cancellation of stale requests. Added indexing.",
])
def test_new_model_or_replayed_edits_cannot_substitute_mechanisms(text):
    p = profile()
    f = experience_facts(p)[0]
    edit = ExperienceEdit(source_id=f.id, employer=f.employer, text=text)
    with pytest.raises(ValueError):
        validate_edits([edit], p, ROLE, declared=declared_skills(ROLE))


def test_clause_binding_rejects_tool_swaps_with_identical_keyword_coverage():
    with pytest.raises(ValueError):
        review_rewrite("Cached profiles in Redis and validated payloads with Pydantic.",
                       "Cached profiles in Pydantic and validated payloads with Redis.")
    review_rewrite("Cached profiles in Redis and validated payloads with Pydantic.",
                   "Validated payloads with Pydantic and cached profiles in Redis.")
    review_rewrite("Reduced duplicate requests with React Query caching.",
                   "Cut duplicate requests using TanStack Query caching.")


def test_rewrite_preserves_the_engineering_contribution():
    with pytest.raises(ValueError, match="ownership"):
        review_rewrite("Built a ticket classifier for payment requests.",
                       "Classified payment requests with a ticket classifier.")
    review_rewrite("Built a ticket classifier for payment requests.",
                   "Developed a ticket classifier for payment requests.")


def test_style_review_detects_repeated_openings_and_unrelated_stack_claims():
    blocks = [Block("heading", "Experience"), Block("bullet", "Built a music editor with undo."),
              Block("bullet", "Built a dashboard. Configured builds with Vite."),
              Block("bullet", "Built reports. Used Git for the application.")]
    quality = scorecard(blocks, ROLE, render_pdf(blocks))
    scores = {r["key"]: r["score"] for r in quality["criteria"]}
    assert scores["english"] < 10 and scores["originality"] < 9


@pytest.mark.parametrize("text", [
    "Used TypeScript generics.",
    "Implemented object-oriented programming in PHP.",
    "Used React Hooks for editor state management.",
    "Used JavaScript ES6+ features.",
    "Cached API responses using Axios.",
    "Indexed embeddings in Pydantic.",
    "Trained a pgvector model.",
])
def test_basic_syntax_and_mistaken_tool_claims_are_flagged(text):
    assert interview_issues(text)


@pytest.mark.parametrize("text", [
    "Used TypeScript generics to enforce the same payload contract across form handlers.",
    "Used Axios to fetch dashboard data and React Query to cache the response.",
    "Cancelled stale requests through an Axios interceptor.",
    "Validated payloads with Pydantic before storing embeddings in PostgreSQL.",
])
def test_valid_technical_relationships_survive_review(text):
    assert not interview_issues(text)


def test_rejected_model_copy_falls_back_to_the_selected_source_without_keyword_completion(monkeypatch):
    p = profile()
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.invalid")
    calls = []
    def model(url, **kwargs):
        payload = json.loads(kwargs["json"]["messages"][1]["content"])
        calls.append(payload)
        assert "role_skills" not in payload
        for fact in payload["source_facts"]:
            assert not {"Axios", "Redis", "Git", "React 19"} & set(fact["relevant_tools"])
        rewrites = {fact["output_key"]: fact["text"] + " Cached API responses using Axios."
                    for fact in payload["source_facts"]}
        return httpx.Response(200, request=httpx.Request("POST",url),
                              json={"message":{"content":json.dumps(rewrites)}})
    monkeypatch.setattr(httpx, "post", model)
    edits, _ = suggest_experience(p, ROLE)
    assert len(calls) == 2 and not edits
    blocks, _, _ = prepare_pdf(p, ROLE, role_plan(p, ROLE), edits)
    assert not any("Axios" in b.text for b in blocks if b.kind == "bullet")
    assert any("cancellation of stale requests" in b.text for b in blocks if b.kind == "bullet")
