"""Editorial review covers actual PDF text, five distinct criteria and the reviewed download contract."""
from io import BytesIO

import pytest
from pypdf import PdfReader

from jobpilot.cv_editor import clean, scorecard, scoped_metric
from jobpilot.cv_pdf import Block, prepare_pdf, render_pdf
from jobpilot.cv_role import role_plan, role_terms, term_present
from jobpilot.domain import Profile
from test_cv_focus import SOURCE
from test_cv_role import MOTU
from test_tailoring import job


def produce(description=MOTU,title="Frontend Developer",source=SOURCE):
    p=Profile(full_name="Jane Doe",active_resume_id="fixture",resume_text=source)
    v=job(description,title)
    return p,v,prepare_pdf(p,v,role_plan(p,v),[])


def test_role_and_required_technology_have_priority_over_alphabetical_order():
    _,v,(blocks,_,_)=produce("Requirements: React and TypeScript required. Axios and Vite preferred.","React Frontend Developer")
    assert role_terms(v)[0].skill=="React"
    text="\n".join(b.text for b in blocks)
    skills=text.split("Technical Skills\n")[1]
    assert skills.index("React")<skills.index("Axios")
    summary=text.split("Summary\n")[1].split("Experience\n")[0]
    assert "React Frontend Developer" in summary and "React" in summary and "TypeScript" in summary
    assert "brochures" not in text and "spreadsheets" not in text


def test_summary_is_rewritten_for_each_position_and_all_terms_survive_pdf_wrapping():
    _,front,(blocks,_,content)=produce()
    _,_,(backend,_,_)=produce("Python FastAPI PostgreSQL APIs required.","Backend Python Engineer")
    def summary_of(items):
        text="\n".join(b.text for b in items)
        return text.split("Summary\n")[1].split("Experience\n")[0]
    assert summary_of(blocks)!=summary_of(backend)
    assert "service APIs" in summary_of(backend)
    text="\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)
    assert all(term_present(t,text) for t in role_terms(front))
    assert "Containerized Development" in {t.skill for t in role_terms(front)}


def test_summary_retains_selected_resume_general_tenure_without_turning_it_into_ai_tenure():
    source=SOURCE.replace("I build React interfaces with TypeScript.","5+ years in software engineering. I build React interfaces with TypeScript.")
    _,_,(blocks,_,_)=produce("Python LLM integration required.","Applied AI Engineer",source)
    text="\n".join(b.text for b in blocks).split("Summary\n")[1].split("Experience\n")[0]
    assert "5+ years in software engineering" in text
    assert "5+ years in AI" not in text


def test_polish_keeps_employers_dates_metrics_and_confident_english():
    messy=SOURCE.replace("Built React forms with TypeScript. Reduced render time by 35%.",
        "Successfully built React forms with TypeScript — seamlessly. Reduced render time by 35%.")
    _,_,(blocks,report,content)=produce(title="Frontend Developer — Remote",source=messy)
    text="\n".join(b.text for b in blocks)
    assert all(value in text for value in ["Current Company | Software Engineer","Previous Company | Developer","2020 - 2023","35%"])
    assert all(value not in text.lower() for value in ["seamlessly","successfully","would","possibly","—","–","print brochures"])
    assert len(PdfReader(BytesIO(content)).pages)<=2
    assert len(report["quality"]["criteria"])==5
    assert {row["key"] for row in report["quality"]["criteria"]}=={"vacancy_fit","ats","technical","readability","structure"}


def test_scope_metrics_count_concrete_controls_without_changing_existing_outcomes():
    text="Built reporting APIs with filtering, sorting and pagination."
    assert "3 workflow controls" in scoped_metric(text)
    assert scoped_metric(scoped_metric(text))==scoped_metric(text)
    measured="Reduced API requests by 28% with validation and retries."
    assert scoped_metric(measured)==measured
    assert clean("I would implement robust and scalable APIs — seamlessly.")=="Implemented APIs."


def test_quality_does_not_give_empty_or_bloated_documents_automatic_ten():
    v=job("React TypeScript required.","Frontend Developer")
    blocks=[Block("name","Jane"),Block("heading","Summary"),Block("text","Passionate engineer.")]
    quality=scorecard(blocks,v,render_pdf(blocks))
    assert quality["minimum"]<9 and quality["covered_role_terms"]==0
    assert next(r for r in quality["criteria"] if r["key"]=="technical")["score"]<9


def test_long_source_is_reviewed_into_two_readable_pages_without_dropping_role_terms():
    source="Jane Doe\nFrontend Engineer\nSummary\nPassionate engineer.\nExperience\n"
    for i in range(5):
        source+=f"Company {i} | Software Engineer\n2020 - 2024\n"
        for j in range(9):
            source+=f"• Built React forms and API integration for workflow {i}{j}. " + "Implemented typed validation and request cancellation. "*8+"\n"
    source+="Skills\nReact TypeScript Python"
    _,v,(blocks,_,pdf)=produce(source=source)
    assert len(PdfReader(BytesIO(pdf)).pages)<=2
    text="\n".join(b.text for b in blocks)
    assert all(f"Company {i} | Software Engineer" in text for i in range(5))
    assert all(term_present(term,text) for term in role_terms(v))

