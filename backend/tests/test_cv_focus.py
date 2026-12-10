from io import BytesIO

from pypdf import PdfReader

from jobpilot.cv_pdf import cv_document, render_pdf
from jobpilot.domain import Profile
from jobpilot.tailoring import ats_plan
from test_tailoring import job

SOURCE = """Jane Doe
Software Engineer
jane@example.invalid
Summary
I build React interfaces with TypeScript. I develop Python APIs using PostgreSQL. I also design print brochures.
Experience
Current Company | Software Engineer
2023 - Present | Remote
• Built React forms with TypeScript. Reduced render time by 35%.
• Built Python endpoints using FastAPI and PostgreSQL.
• Designed unrelated print brochures.
Previous Company | Developer
2020 - 2023 | Remote
• Built Python reporting APIs with PostgreSQL.
• Maintained unrelated spreadsheets for the office.
Selected Projects
Frontend forms
Built React forms with TypeScript and validation.
Backend reporting
Built Python reporting APIs using PostgreSQL.
Chess glossary
Compiled a multilingual glossary of chess openings.
Technical Skills
React, TypeScript, Python, FastAPI, PostgreSQL, Photoshop
Education
School | Software Engineering | 2020
Languages
English B2 | Russian native"""


def render(description, title):
    profile = Profile(full_name="Jane Doe", resume_text=SOURCE)
    vacancy = job(description, title)
    blocks, report = cv_document(profile, vacancy, ats_plan(profile, vacancy), [])
    text = "\n".join(block.text for block in blocks)
    pdf_text = " ".join(page.extract_text() for page in PdfReader(BytesIO(render_pdf(blocks))).pages)
    return text, report, pdf_text


def test_different_vacancies_keep_different_cases_without_changing_history():
    frontend, front_report, pdf = render("Requirements: React and TypeScript. Build forms.", "Frontend Engineer")
    backend, back_report, _ = render("Requirements: Python FastAPI PostgreSQL. Build reporting APIs.", "Backend Engineer")
    assert "Reduced render time by 35%." in frontend and "35%" in pdf
    assert "Built Python endpoints" not in frontend and "Backend reporting" not in frontend
    assert "Built Python endpoints" in backend and "Frontend forms" not in backend
    assert "Chess glossary" not in frontend + backend
    assert "print brochures" not in frontend + backend
    for text in (frontend, backend):
        assert all(value in text for value in ["Current Company | Software Engineer", "2023 - Present",
            "Previous Company | Developer", "2020 - 2023", "English B2", "Software Engineering | 2020"])
        assert len(text) < len(SOURCE)
    assert front_report["omitted_count"] > 0 and back_report["omitted_count"] > 0
    assert any("print brochures" in item["text"] for item in front_report["omitted"])


def test_skills_are_filtered_to_supported_vacancy_terms():
    text, _, _ = render("Requirements: React, TypeScript, Kubernetes.", "Frontend Engineer")
    skills = text.split("Technical Skills\n")[1].split("\nEducation")[0]
    assert "React" in skills and "TypeScript" in skills
    assert "Python" not in skills and "Photoshop" not in skills and "Kubernetes" not in skills


def test_required_stated_tenure_remains_in_summary_without_inflation():
    profile = Profile(resume_text="Jane Doe\nSummary\nI have 5 years of software experience. I build Python APIs. I design brochures.")
    vacancy = job("Requirements: 5 years of software experience. Python is required.")
    blocks, _ = cv_document(profile, vacancy, ats_plan(profile, vacancy), [])
    text = " ".join(block.text for block in blocks)
    assert "5 years" in text and "I build Python APIs." in text and "brochures" not in text


def test_projects_move_only_to_explicit_employer_and_approaches_stay_outside_history():
    source = SOURCE.replace("Built React forms with TypeScript and validation.",
                            "Built React forms with TypeScript and validation at Current Company.")
    profile = Profile(full_name="Jane Doe", resume_text=source)
    vacancy = job("React TypeScript Python reporting APIs required.", "Software Engineer")
    cases = [{"title": "Replay-safe release", "steps": ["Design a replayable event log.", "Test duplicate events against stored invariants."]}]
    blocks, report = cv_document(profile, vacancy, ats_plan(profile, vacancy), cases)
    text = "\n".join(b.text for b in blocks)
    assert "Selected Projects" not in text and "I would" not in text
    experience = text.split("\nExperience\n")[1].split("\nTechnical Skills\n")[0]
    current, previous = experience.split("Previous Company | Developer")
    assert "Frontend forms" in current and "Frontend forms" not in previous
    assert "Replay-safe release" not in experience and "Backend reporting" not in experience
    assert text.index("Replay-safe release") > text.index("\nTechnical Skills\n")
    assert any(p["project"] == "Frontend forms" and p["target"] == "Current Company" for p in report["project_placements"])


def test_case_language_rejects_hedging_and_past_claims():
    import pytest
    from pydantic import ValidationError
    from jobpilot.cv_concepts import ProjectConcept
    for step in ["Maybe build an API.", "Consider adding retries.", "I built a platform for Google.", "Constructed a gateway for a client."]:
        with pytest.raises(ValidationError):
            ProjectConcept(title="API guardrails", steps=[step, "Test retries against duplicate events."])


def test_quality_cases_accept_precise_technical_verbs_without_restricting_creativity():
    from jobpilot.cv_concepts import ProjectConcept
    project = ProjectConcept(title="Transactional event replay", steps=[
        "Inject duplicate webhook events during an interrupted ledger transaction.",
        "Introduce idempotency keys and verify ledger invariants after recovery."])
    assert len(project.steps) == 2


def test_cv_model_thinking_policy_uses_the_selected_cv_model(monkeypatch):
    from jobpilot.assistant_model import model_options
    from jobpilot.config import settings
    monkeypatch.setattr(settings(), "assistant_model_name", "gemma3:4b")
    assert model_options("qwen3.5:9b-q4_K_M") == {"model": "qwen3.5:9b-q4_K_M", "think": False}
