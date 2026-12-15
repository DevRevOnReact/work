"""Paraphrased from https://tensorpass.app/careers/ai-engineer (December 2026).
Synthetic candidate, no external services needed.
"""

from test_cv_pipeline import profile
from test_tailoring import job

from jobpilot.cv_mandatory import hits, plan, practical
from jobpilot.cv_pdf import prepare_pdf
from jobpilot.cv_pipeline import final_review, prepare_context
from jobpilot.cv_role import role_plan
from jobpilot.cv_synthesizer import context
from jobpilot.models import Resume

VACANCY = job(
    """What you will do
Maintain provider connectors for ChatGPT, Claude, Gemini, Grok and OpenRouter.
Route requests by account quota and model capabilities.
Build TypeScript features with tests, MCP servers, tool calls and structured answers.
Who you are
Shipped a production product using language models with tools and evaluation.
Integrate OpenAI, Anthropic and Google APIs including streaming formats and tool calls.
Ship TypeScript with tests.
Prior implementation of an MCP server.
Nice to have
OAuth flows and evaluation sets for prompt injection.""",
    "AI Engineer",
).model_copy(update={"company": "TensorPass", "canonical_url": "https://tensorpass.app/careers/ai-engineer"})
MCP = "Built an MCP server that registered invoice lookup tools with input schemas and request handlers."
TESTS = "Wrote TypeScript integration tests with mocked provider responses to catch missing invoice fields."
STREAM = "Parsed OpenAI streaming deltas into complete tool calls and validated their arguments against JSON schemas."
EVAL = "Shipped a production LLM assistant that dispatched tool calls and evaluated tool selections against labelled examples."


def test_instant_scenarios_are_review_only(db):
    from jobpilot.cv_alternatives import instant

    original = profile(
        "Connected the editor to generation jobs with progress updates, provider callbacks, and retries.\n• Built an LLM-assisted CRM import with review of ambiguous column mappings and invalid rows."
    )
    p, trace = prepare_context(db, original, VACANCY, [], online=False)
    blocks, _, content = prepare_pdf(p, VACANCY, role_plan(p, VACANCY), [])
    final_review(trace, p, VACANCY, blocks, [], content)
    ctx = context(original, Resume(id="test", sha256="test"), trace, [])
    proposals = instant(ctx)
    assert {label for item in proposals for label in item["covers"]} == {r["label"] for r in plan(VACANCY)}
    assert all(item["match"] and item["text"] not in p.resume_text for item in proposals)
    assert trace["mandatory_coverage"]["covered"] == 0
    assert instant({**ctx, "projects": []}) == []


def test_assignment_and_selection_require_workflow_overlap(db):
    from jobpilot.cv_alternatives import briefs, rank, MODELS

    original = profile(
        "Connected the editor to generation jobs with progress updates, provider callbacks, and retries.\n"
        "• Built a sales assistant that converts questions into typed reporting plans and parameterized SQL.\n"
        "• Implemented chorus rewrites tied to a draft version. Users can undo a rewrite."
    )
    p, trace = prepare_context(db, original, VACANCY, [], online=False)
    blocks, _, pdf = prepare_pdf(p, VACANCY, role_plan(p, VACANCY), [])
    final_review(trace, p, VACANCY, blocks, [], pdf)
    ctx = context(original, Resume(id="test", sha256="test"), trace, [])
    tasks = briefs(ctx)
    assert len({item["work"] for item in tasks}) == 3
    assert all("employer" not in item for item in tasks)
    good = (
        "Buffered Anthropic streaming chunks by generation job ID in the editor. "
        "Late chunks from a cancelled job no longer overwrite a new song."
    )
    wrong = (
        "Buffered Anthropic streaming chunks by request ID in the medical portal. "
        "Late chunks from a cancelled request no longer overwrite patient records."
    )
    generic = "Parsed Anthropic streaming events and buffered partial response chunks before rendering the completed message."
    chosen = rank(ctx, {MODELS[0]: [wrong, generic, good]})
    assert chosen[0]["text"] == good
    assert "generation jobs" in chosen[0]["match"]["text"]
    assert wrong not in [item["text"] for item in chosen]


def test_case_editor_keeps_consequence_and_drops_unrelated_claim():
    from jobpilot.cv_alternatives import edit_pair

    text = (
        "Buffered streaming events by job ID. The editor checks the current job. "
        "It ignores late updates, ensuring the checkout always succeeds."
    )
    assert edit_pair(text) == (
        "Buffered streaming events by job ID. The editor checks the current job and ignores late updates."
    )
    assert not edit_pair("Buffered events. High latency discards updates.")


def test_briefs_follow_other_vacancies_without_ai_keywords():
    from jobpilot.cv_alternatives import briefs

    for skill, work in [
        ("React", "Built a React checkout with optimistic cart updates."),
        ("PostgreSQL", "Indexed PostgreSQL invoices by tenant and billing date."),
        ("Docker", "Built Docker images for the reporting service."),
    ]:
        ctx = {
            "requirements": {"pending": plan(job(f"Requirements:\n{skill} required.", "Developer"))},
            "projects": [{"id": "1", "text": work, "period": "2022 - 2025"}],
        }
        assert briefs(ctx)[0]["work"] == work
        assert briefs(ctx)[0]["target"] == skill


def test_tensorpass_mandatory_first_through_pdf(db, monkeypatch):
    from jobpilot import cv_retrieval

    seen = set()

    def lookup(topic, day):
        seen.add(topic)
        return {"repositories": []}

    monkeypatch.setattr(cv_retrieval, "public_lookup", lookup)
    monkeypatch.setattr(cv_retrieval, "page_topics", lambda *args: [])
    original = profile(
        "\n• ".join(
            [
                "Integrated the MCP client with remote servers using JSON schemas.",
                "Built TypeScript dashboards with lazy loading for large reports.",
                "Optimized React dashboards by splitting the bundle into smaller chunks.",
                "Cached billing reports in Redis with per-user keys.",
                MCP,
                TESTS,
                STREAM,
                EVAL,
            ]
        )
    )
    p, trace = prepare_context(db, original, VACANCY, [], online=True)
    blocks, _, content = prepare_pdf(p, VACANCY, role_plan(p, VACANCY), [])
    final_review(trace, p, VACANCY, blocks, [], content)
    audit = trace["mandatory_coverage"]
    assert {b["bullet"] for b in audit["bullets"]} == {MCP, TESTS, STREAM, EVAL}
    assert audit["total"] == 10 and audit["covered"] == 6
    assert all(b["practical"] and b["sources"] for b in audit["bullets"])
    assert seen == {"server-tools", "typed-tests", "provider-stream", "tool-execution", "model-evals"}
    ctx = context(original, Resume(id="test", sha256="test"), trace, [])
    assert {r["label"] for r in ctx["requirements"]["pending"]} == {
        "Anthropic streaming",
        "Anthropic tool calls",
        "Gemini streaming",
        "Gemini tool calls",
    }
    assert {g["skill"] for g in ctx["gaps"][:2]} == {"Gemini", "Anthropic"}


def test_tensorpass_no_credit_for_near_misses():
    rows = plan(VACANCY)
    assert not practical("OpenAI, TypeScript, streaming, tool calls, MCP server, regression tests.")
    for text in [
        "Built a client for an MCP server that exposed schema-validated tools.",
        "Built TypeScript dashboards with lazy loading. Wrote Python tests using mocked API responses.",
        "Integrated the OpenAI API with invoice processing using JSON schemas.",
        "Never built an MCP server with registered tool handlers.",
    ]:
        assert not hits(rows, text)
