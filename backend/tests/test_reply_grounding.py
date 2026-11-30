import pytest
from jobpilot.reply_grounding import answer_mode, grounding_errors, proposed_answer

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
    assert not grounding_errors("I aim to build accessible interfaces by leveraging my experience building React forms and TypeScript API integrations.", FACTS, ["source.1"], "motivation")


def test_motivation_can_reference_real_tasks_without_claiming_company_employment():
    assert not grounding_errors("I'm interested in the role's focus on accessible forms. I would start by understanding the main user journeys.", FACTS, [], "motivation")


def test_unknown_link_and_internal_fact_tags_remain_rejected():
    assert grounding_errors("My portfolio is https://invented.invalid/", FACTS, [], "motivation")
    assert grounding_errors("I built React forms (f1).", FACTS, ["source.1"], "experience")


@pytest.mark.parametrize("quantity", ["seven", "seven-plus", "thirty", "one hundred", "five and a half", "seven point five"])
@pytest.mark.parametrize("mode", ["experience", "motivation", "approach"])
def test_spelled_tenure_cannot_bypass_numeric_grounding(quantity, mode):
    facts = {"experience": "Documented total experience: 5.66 years."}
    assert grounding_errors(f"I bring my {quantity} years of software development experience to the role.",
                            facts, ["experience"], mode)


def test_spelled_tenure_is_accepted_only_when_supported_and_not_assigned_to_a_skill():
    facts = {"experience": "Five years of total experience.", "skills": "React"}
    assert not grounding_errors("I have five years of total experience.", facts, ["experience"], "experience")
    assert grounding_errors("I have five years of React experience.", facts, list(facts), "experience")
    assert grounding_errors("I have five years of total experience.", {"source.0": "Built five projects."}, ["source.0"], "experience")


def test_cited_tasks_from_different_employers_do_not_become_one_project():
    facts = {"source.1": "Built a React editor.", "source.2": "Documented Storybook components and mentored developers."}
    contexts = {"source.1": "Northstar", "source.2": "Meridian"}
    text = "At Northstar, I built a React editor. I documented Storybook components and mentored developers."
    assert "unverified employer/project association" in grounding_errors(text, facts, list(facts), "experience", contexts)
    assert not grounding_errors(text, facts, list(facts), "experience", {key: "Northstar" for key in facts})
    separate = "At Northstar, I built a React editor. At Meridian, I documented Storybook components and mentored developers."
    assert not grounding_errors(separate, facts, list(facts), "experience", contexts)


def test_inline_employment_evidence_still_keeps_unscoped_projects_separate():
    facts = {"source.1": "At Northstar I developed a React editor.", "source.2": "Implemented role-based access to logistics workflows."}
    text = "At Northstar I developed a React editor and implemented role-based access control."
    assert "unverified employer/project association" in grounding_errors(text, facts, list(facts), "experience")
    assert "unverified past task" in grounding_errors(text, facts, ["source.1"], "experience")


@pytest.mark.parametrize("mode", ["experience", "approach", "motivation"])
def test_project_coreference_cannot_transfer_another_employers_actions(mode):
    facts = {"source.1": "Built a React editor.", "source.2": "Cut sign-in from four steps to two and added role-based access to logistics workflows."}
    contexts = {"source.1": "Northstar", "source.2": "Meridian"}
    text = ("At Northstar, I built a React editor. This project involved reducing sign-in steps from four to two "
            "and integrating role-based access controls.")
    assert "unverified employer/project association" in grounding_errors(text, facts, list(facts), mode, contexts)


@pytest.mark.parametrize("mode", ["experience", "approach", "motivation"])
def test_motivation_does_not_claim_vacancy_accessibility_requirements_as_personal_expertise(mode):
    assert grounding_errors("The role aligns with my expertise in React, TypeScript, and WCAG compliance.", FACTS, list(FACTS), mode)
    assert not grounding_errors("I would add accessibility checks and validate WCAG requirements before merging.", FACTS, [], "approach")


def test_experience_answer_checks_non_first_person_assertions():
    assert grounding_errors("The editor integrated Python services and role-based access control.", FACTS, list(FACTS), "experience")


def test_one_project_answer_cannot_merge_employers_by_omitting_their_names():
    facts = {"source.1": "Built a React editor.", "source.2": "Implemented role-based access control."}
    contexts = {"source.1": "Northstar", "source.2": "Meridian"}
    text = "I built a React editor and implemented role-based access control."
    assert "multiple employment contexts for one project" in grounding_errors(text, facts, list(facts), "experience", contexts, "Describe one relevant project?")
    assert not grounding_errors(text, facts, list(facts), "experience", contexts, "Describe your overall experience?")


def test_future_plan_removes_past_experience_from_another_employer():
    text = ("I would automate accessibility tests with Playwright. "
            "Leveraging my Storybook experience from Northstar, I would streamline code reviews.")
    assert proposed_answer(text) == "I would automate accessibility tests with Playwright."
    facts = {"source.1": "Documented Storybook components and mentored developers."}
    assert grounding_errors(text, facts, list(facts), "motivation", {"source.1": "Meridian"})


@pytest.mark.parametrize("text", [
    "Drawing on my time at Northstar, I would automate reviews.",
    "I was a lead at Northstar and would manage the team.",
    "I would use my previous commercial expertise in WCAG.",
    "Having delivered an editor, I would use that experience.",
])
def test_plan_does_not_accept_embedded_personal_history(text):
    assert not proposed_answer(text)


def test_plan_stays_specific_without_candidate_history_or_cv_citations():
    text = "I would profile rendering, isolate expensive validation, and add Playwright checks. This would help detect regressions before merging."
    assert proposed_answer(text) == text
