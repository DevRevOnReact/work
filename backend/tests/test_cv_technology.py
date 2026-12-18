"""Release, scope and mechanism checks in the actual generation path."""

import json

import httpx
import pytest
from test_cv_feedback import SAMPLES
from test_tailoring import job

from jobpilot import cv_direct, cv_technology
from jobpilot.config import settings
from jobpilot.cv_focus import VacancyFocus
from jobpilot.cv_pdf import Block
from jobpilot.cv_pipeline import requirements

CURRENT = "Jan 2024 - Present"


@pytest.mark.parametrize(
    "text,day",
    [
        ("Next.js 16+", "2025-10-22"),
        ("Next.js 16.0.2", "2025-11-12"),
        ("React.js v19", "2024-12-05"),
        ("Node.js 22", "2024-04-24"),
        ("Python 3.11", "2022-10-24"),
        ("Vue 3.5", "2024-09-03"),
    ],
)
def test_stable_releases(text, day):
    (ref,) = cv_technology.references(text)
    assert ref.release == day
    assert ref.url.startswith("https://")
    assert not cv_technology.references("React 5+ years, reduced latency by 20%.")


@pytest.mark.parametrize(
    "text",
    [
        "Configured Next.js 15 Cache Components to reuse cached output.",
        "Enabled experimental_ppr on Next.js 16.",
        "Used React 18 useActionState to handle pending submissions.",
        "Updated cached pages with updateTag in Route Handlers.",
        "Implemented PPR and Cache Components in Next.js 16.",
        "Used useMemo to cancel API requests while calculating totals.",
        "Used PPR to prevent CSRF while rendering the static shell and streaming widgets.",
        "Built workers with Python 3.10 and asyncio.TaskGroup to await child tasks.",
        "Implemented Vue 3.3 defineModel to emit updates for v-model.",
        "Built checkout with Next.js 99.",
    ],
)
def test_disallow_wrong_version_or_operation(text):
    assert cv_technology.validate(text, CURRENT)


def test_concrete_mechanisms_and_version_boundaries():
    text = SAMPLES[0]
    assert not cv_technology.validate(text, "Jan 2025 - 2025-10-22")
    assert cv_technology.validate(text, "Jan 2025 - 2025-10-21")
    assert cv_technology.validate(text, "Jan 2025 - Oct 2025")
    assert cv_technology.validate(text, "")
    assert not cv_technology.validate("Awaited child tasks with asyncio.TaskGroup in Python 3.11.", CURRENT)
    assert cv_technology.validate("Built the dashboard in Next.js 16.", CURRENT, targets="Next.js 16 PPR.")
    assert not cv_technology.validate("Called updateTag in a Server Action to expire tagged data.", CURRENT)


def test_research_selects_only_dated_relevant_project_and_repairs_missing_mechanism(monkeypatch):
    vacancy = job("Requirements\nNext.js 16, Cache Components, PPR.", "Web Engineer")
    blocks = [Block("heading", "Experience")]
    for name, period, workflow in [
        ("Old", "Jan 2023 - Mar 2025", "Built a checkout dashboard with Next.js and React."),
        ("Other", CURRENT, "Tuned database indexes and SQL joins."),
        ("Shop", CURRENT, "Built the checkout dashboard with React."),
    ]:
        blocks.extend([Block("subheading", name), Block("meta", period), Block("bullet", workflow)])
    calls = []

    def answer(url, json, timeout):
        from json import dumps, loads

        payload = loads(json["messages"][1]["content"])
        task = payload["assignments"]["case_0"]
        calls.append(task)
        assert task["workflow"] == blocks[-1].text
        assert "2025-10-22" in str(task["official_api_notes"])
        assert "static shell" in str(task["official_api_notes"])
        result = SAMPLES[0] if len(calls) > 1 else "Implemented PPR and Cache Components in Next.js 16."
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"message": {"content": dumps({"case_0": result})}}
        )

    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(httpx, "post", answer)
    ctx = {"all_resumes": True}
    req = requirements(vacancy)
    items = cv_direct.generate(vacancy, req, blocks, ctx)
    assert len(calls) == 2 and calls[1]["repair"]
    assert items[0]["match"]["employer"] == "Shop" and not ctx["issues"]
    assert not cv_direct.generate(vacancy, req, blocks[:4], ctx)
    assert len(calls) == 2 and "2025-10-22" in json.dumps(ctx["issues"])


def test_measured_outcome_survives_source_selection():
    focus = VacancyFocus(job("Requirements\nReact required.", "Frontend Engineer"))
    rows = ["Built React forms.", "Built React forms and reduced render time by 35%."]
    assert focus.select_experience(rows, 1, 500) == [1]
