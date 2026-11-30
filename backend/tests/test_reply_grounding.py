import pytest
from jobpilot.reply_grounding import answer_mode, grounding_errors

FACTS = {"source.1": "Built React forms and TypeScript API integrations."}


def test_proposed_technical_solution_may_go_beyond_resume_without_inventing_history():
    text = "I would profile render commits, isolate expensive validation, and add focused Playwright tests before considering caching."
    assert not grounding_errors(text, FACTS, [], "approach")
    assert answer_mode("How would you improve this slow form?") == "approach"
    assert answer_mode("How would you describe your experience with React?") == "experience"


@pytest.mark.parametrize("mode", ["experience", "approach", "motivation"])
def test_creativity_never_turns_a_requirement_into_past_experience(mode):
    assert grounding_errors("I have 20 years of Python experience.", FACTS, ["source.1"], mode)
    assert grounding_errors("My past experience includes training neural models.", FACTS, [], mode)


def test_supported_experience_and_a_new_plan_can_coexist_in_one_answer():
    text = "I built React forms and TypeScript API integrations. I would now profile slow renders and introduce Playwright checks."
    assert not grounding_errors(text, FACTS, ["source.1"], "experience")


def test_motivation_can_reference_real_tasks_without_claiming_company_employment():
    assert not grounding_errors("I'm interested in the role's focus on accessible forms. I would start by understanding the main user journeys.", FACTS, [], "motivation")


def test_unknown_link_and_internal_fact_tags_remain_rejected():
    assert grounding_errors("My portfolio is https://invented.invalid/", FACTS, [], "motivation")
    assert grounding_errors("I built React forms (f1).", FACTS, ["source.1"], "experience")
