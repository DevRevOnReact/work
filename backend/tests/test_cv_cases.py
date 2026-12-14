from types import SimpleNamespace

import pytest

from jobpilot.cv_cases import compose_cases
from jobpilot.cv_experience import ExperienceEdit, validate_edits
from jobpilot.cv_knowledge import records
from jobpilot.cv_pipeline import final_review, prepare_context
from jobpilot.cv_pdf import prepare_pdf
from jobpilot.cv_review import review_rewrite, trim_model_filler
from jobpilot.cv_role import role_plan
from jobpilot.domain import Profile
from test_tailoring import job


def fixture():
    p = Profile(
        active_resume_id="a",
        resume_text="""Jane Doe
Experience
Example | Engineer
Jan 2020 - Mar 2023
• Built CRM dashboards in TypeScript.
• Cut CRM dashboard time to interactive by 25% through code splitting.
Skills
TypeScript""",
    )
    rows = records(p)
    for row in rows:
        row.update(semantic=0.55, project="Sales")
    return p, rows


def test_pairing_requires_scope_and_role():
    p, rows = fixture()
    v = job("Improve dashboard performance with TypeScript.")
    assert compose_cases(p, v, rows)[1]
    assert not compose_cases(p, job("Payroll.", "Accountant"), rows)[1]
    for key in ["project", "period", "employer"]:
        assert not compose_cases(p, v, [rows[0], {**rows[1], key: "other"}])[1]


def test_composed_bullet_survives_review_and_pdf():
    p, rows = fixture()
    v = job("Requirements: TypeScript required. Improve dashboard performance.", "Frontend Engineer")
    card = {
        "anchor": rows[0]["id"],
        "implementation": "Built CRM dashboards in TypeScript for sales teams.",
        "project": "Sales",
    }
    p.resume_text = p.resume_text.replace("Built CRM dashboards in TypeScript.", "Added invoice reminders.")
    card["anchor"] = records(p)[0]["id"]
    db = SimpleNamespace(
        get=lambda *_: SimpleNamespace(facts={"resumes": {"a": {"sha256": "s", "experience_cards": [card]}}})
    )
    p, trace = prepare_context(db, p, v, [(SimpleNamespace(id="a", sha256="s"), p)], online=False)
    (case,) = trace["case_plans"]
    assert len(case["parts"]) == 2
    text = case["text"].replace("Built CRM", "Developed CRM")
    edit = ExperienceEdit(source_id=case["id"], employer=case["employer"], text=text)
    validate_edits([edit], p, v)
    blocks, report, content = prepare_pdf(p, v, role_plan(p, v), [edit.model_dump()])
    final_review(trace, p, v, blocks, [edit], content)
    assert case["included"] and report["quality"]["pages"] == 1
    assert sum("25%" in b.text for b in blocks if b.kind == "bullet") == 1
    wrong = text.replace("sales teams.", "sales teams by 25%.").replace("interactive by 25%", "interactive")
    with pytest.raises(ValueError):
        validate_edits([edit.model_copy(update={"text": wrong})], p, v)


def test_trim_only_empty_purpose_in_a_case():
    first = "Implemented REST APIs for CRM operations"
    second = "Cached frequent reads to reduce repeated database work."
    draft = f"{first} to serve data access needs. {second}"
    assert trim_model_filler(draft) == f"{first}. {second}"
    specific = f"{first} to meet user needs identified in accessibility tests."
    assert trim_model_filler(specific) == specific


def test_two_features_are_not_a_causal_claim():
    with pytest.raises(ValueError, match="cause and effect"):
        review_rewrite(
            "Added retries. Settings persist through signup.",
            "Added retries so settings persist through signup.",
        )


def test_new_domain_needs_two_distinct_requirements_and_named_project():
    p = Profile(
        active_resume_id="a",
        resume_text="""Jane Doe
Experience
Acme | Developer
Jan 2020 - Mar 2023
• Built Python services for invoice processing.
• Indexed PostgreSQL tables for invoice lookups.
Skills
Python""",
    )
    rows = records(p)
    for f in rows:
        f.update(origin="owner", project="Invoice reconciliation", semantic=0.5)
    assert not compose_cases(p, job("Python required."), rows)[1]
    _, cases = compose_cases(p, job("Python and PostgreSQL required."), rows)
    assert cases[0]["angle"] == "project delivery"
