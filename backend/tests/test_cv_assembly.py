"""Generated Experience bullets must add information while retaining the source."""

from io import BytesIO

from pypdf import PdfReader

from jobpilot.cv_assembly import assemble
from jobpilot.cv_pdf import Block, render_pdf

ORIGINAL = [
    Block("heading", "Experience"),
    Block("subheading", "Shop | Engineer"),
    Block("meta", "Jan 2021 - Mar 2024"),
    Block("bullet", "Led the checkout platform migration."),
    Block("text", "Cached search results with Redis, reducing database load by 45%."),
]
OUTCOME = "Customers see a consistent total after refreshing the page."
CACHE = "Cached checkout prices in Redis by currency and region."
INVALIDATE = "Invalidated checkout prices when merchants changed their catalog."


def draft(text, topic="caching", *, role=1, workflow="source-a"):
    return {
        "text": text,
        "match": {"index": role, "employer": "Shop | Engineer"},
        "workflow_id": workflow,
        "targets": [topic],
    }


def test_preserve_source_achievements_and_skip_paraphrases():
    cases = [
        draft("Stored search results in a Redis cache to reduce load on the database."),
        draft("Led the checkout platform migration and added a rollback path."),
        draft("Prevented duplicate charges with idempotency keys for invoice payments."),
        draft("Protected invoice payments using idempotency keys to prevent duplicate charges."),
    ]
    result, _, used = assemble(ORIGINAL, render_pdf(ORIGINAL), cases)
    assert used == cases[1:3]
    assert all(block in result for block in ORIGINAL)


def test_merge_related_implementations_once_and_replay_exact_pdf():
    cases = [draft(CACHE + " " + OUTCOME), draft(INVALIDATE + " " + OUTCOME, "updates")]
    original = render_pdf(ORIGINAL)
    result, content, used = assemble(ORIGINAL, original, cases)
    assert len(used) == 1
    assert used[0]["targets"] == ["caching", "updates"]
    assert used[0]["text"] == f"{CACHE} {INVALIDATE} {OUTCOME}"
    assert result[3] == Block("bullet", used[0]["text"])
    assert assemble(ORIGINAL, original, used) == (result, content, used)
    rendered = " ".join(PdfReader(BytesIO(content)).pages[0].extract_text().split())
    assert "45%" in rendered and CACHE in rendered and INVALIDATE in rendered
    assert cases[0]["text"] == CACHE + " " + OUTCOME
    # User feedback requests must remain individually attributable.
    assert assemble(ORIGINAL, original, cases, allow_replace=False)[2] == cases


def test_no_cross_role_or_unrelated_merges_even_for_same_stack():
    blocks = ORIGINAL + [
        ORIGINAL[1],
        Block("meta", "Apr 2024 - Present"),
        Block("bullet", "Led the wholesale rollout."),
    ]
    cases = [
        draft(CACHE),
        draft(INVALIDATE, role=5),
        draft("Validated checkout prices against currency rules.", workflow="source-b"),
        draft("Cached warehouse allocations in Redis to avoid scanning inventory on every shipment."),
    ]
    result, _, used = assemble(blocks, render_pdf(blocks), [*cases, draft(INVALIDATE)])
    assert used == cases
    assert result[-2].text == INVALIDATE
    assert result[4].text == cases[2]["text"]


def test_old_or_unattributed_case_cannot_bypass_technical_review():
    case = draft("Implemented Next.js 16 Cache Components to cache the product catalog.")
    case["match"].pop("index")  # Legacy proposals resolve by employer.
    assert assemble(ORIGINAL, render_pdf(ORIGINAL), [case])[2] == []


def test_separate_release_contexts_even_when_the_project_is_the_same():
    cases = [
        draft("Isolated React 17 checkout forms to limit rendering while editing shipping addresses."),
        draft("Batched state updates in React 18 checkout forms after the pricing request resolved."),
    ]
    assert assemble(ORIGINAL, render_pdf(ORIGINAL), cases)[2] == cases


def test_caching_and_validation_do_not_borrow_context_on_replay():
    original = render_pdf(ORIGINAL)
    cases = [
        draft(CACHE),
        draft("Cached checkout prices after every catalog update.", workflow="source-b"),
        draft("Validated checkout prices after every catalog update."),
    ]
    result, content, used = assemble(ORIGINAL, original, cases)
    assert len(used) == 2
    assert cases[1] in used
    assert assemble(ORIGINAL, original, used) == (result, content, used)
