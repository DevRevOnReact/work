from test_tailoring import job

from jobpilot.cv_editor import refine
from jobpilot.cv_pdf import Block
from jobpilot.cv_practice import concise_case, vary_opening
from jobpilot.domain import Profile


def test_distinct_metrics_keep_their_own_mechanisms():
    first = "Reduced payment regressions by 30-40% through transaction validation, idempotent retries and automated testing."
    second = "Reduced initial bundle size by 20-25% through code splitting and lazy loading."
    revised = vary_opening(second, [first])
    assert revised == "Used code splitting and lazy loading, reducing initial bundle size by 20-25%."
    assert vary_opening(second, []) == second
    assert vary_opening(revised, [first]) == revised


def test_remove_ui_narration_without_erasing_conditions():
    original = (
        "Developed a RAG support agent using LangGraph and PostgreSQL for intelligent event discovery. "
        "The system retrieves relevant venue details before presenting them in the user interface."
    )
    revised = concise_case(original)
    assert "LangGraph and PostgreSQL for event discovery" in revised
    assert "The agent retrieves relevant venue details for display." in revised
    technical = "Configured retries for a service. The system retries after 30 seconds only on timeout."
    assert concise_case(technical) == technical
    assert concise_case(revised) == revised


def test_equivalent_sentences_deduplicate_only_within_employer():
    first = "Built reporting APIs using PostgreSQL for finance teams."
    second = "Developed reporting APIs with PostgreSQL for finance teams."
    other = "Built reporting APIs using PostgreSQL for warehouse staff."
    rows = [
        Block("heading", "Experience"),
        Block("subheading", "Acme"),
        Block("bullet", first),
        Block("bullet", second),
        Block("bullet", other),
        Block("subheading", "Shop"),
        Block("bullet", second),
    ]
    profile = Profile(evidence={"cv_align_experience": True})
    result = refine(rows, profile, job(), expand=False)
    work = [b.text for b in result if b.kind == "bullet"]
    assert len(work) == 3
    assert sum("finance teams" in line for line in work) == 2
    assert sum("warehouse staff" in line for line in work) == 1
