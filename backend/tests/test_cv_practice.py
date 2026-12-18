"""Engineering outcomes need a concrete mechanism in the correct clause."""

import pytest

from jobpilot.cv_practice import clean_case, problems


@pytest.mark.parametrize(
    "draft",
    [
        "Implemented React and TypeScript.",
        "Built a scalable web application with Next.js 16 and React.",
        "Configured useMemo to cache booking calculations. This reduced network requests.",
        "Reduced duplicate API calls with useDeferredValue.",
        "Used React.lazy for reports to reduce backend latency.",
        "Suspense fetches data when the page loads.",
        "Validated incoming API responses using TypeScript interfaces.",
        "Configured readiness probes to restart failed containers.",
        "Configured Redis TTLs for checkout prices. This automatically refreshes stale data.",
        "Prepared statements enforced row-level security.",
        "Generated document embeddings with pgvector.",
        "Deferred chart rendering until the report loads. This increased sales.",
    ],
)
def test_unsupported_effects_and_lists(draft):
    assert problems(clean_case(draft))


@pytest.mark.parametrize(
    "text",
    [
        "Used useMemo to sort checkout rows and AbortController to cancel stale requests.",
        "Deferred list rendering with useDeferredValue. A debounced input reduced API calls.",
        "Validated API responses with Zod before passing data to typed TypeScript forms.",
        "Configured readiness probes for traffic and liveness probes to restart unhealthy containers.",
        "Set Redis TTLs for checkout prices. A worker refreshed stale entries.",
        "Bound query parameters to keep user input separate from SQL statements.",
        "Generated embeddings with a local model and used pgvector for nearest neighbor search.",
        "Rendered a loading fallback with Suspense while React.lazy loaded the report editor.",
    ],
)
def test_separate_mechanisms_in_same_case(text):
    assert not problems(text)


def test_edit_preserves_measurement_and_implementation():
    source = "Cached product totals in Redis for checkout. Reduced request latency by 35%."
    assert problems("Used Redis to handle product totals for checkout.", source=source)
    assert problems("Cached checkout totals in Redis. Reduced request latency by 35 ms.", source=source)
    assert not problems("Cached checkout totals in Redis. Reduced request latency by 35%.", source=source)
    source = "Cached checkout prices in Redis. Validated checkout forms with Zod."
    assert problems("Cached checkout prices in Zod. Validated checkout forms with Redis.", source=source)


def test_compact_phrasing_keeps_real_outcome():
    draft = "Successfully implemented robust and scalable checkout forms in order to validate orders. This dramatically improved efficiency."
    assert clean_case(draft) == "Implemented checkout forms to validate orders."
    for original in (
        "Reduced latency from 950 ms to 230 ms through caching.",
        "Used robust regression to fit noisy measurements.",
        "useDeferredValue delayed rendering until the next input.",
        "Reduced duplicate submissions by checking idempotency keys.",
    ):
        assert clean_case(original) == original
