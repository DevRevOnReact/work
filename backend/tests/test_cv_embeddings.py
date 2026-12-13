import httpx
import pytest
from jobpilot import cv_embeddings as emb
from jobpilot.config import settings
from jobpilot.cv_focus import VacancyFocus
from jobpilot.cv_knowledge import records, retrieve
from test_cv_pipeline import profile
from test_tailoring import job


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    emb._cache.clear()
    monkeypatch.setattr(settings(), "cv_local_embeddings", True)
    yield
    emb._cache.clear()


def test_local_only_cached_ranking_and_semantic_retrieval(monkeypatch):
    calls = []

    def respond(self, url, json, **kwargs):
        assert url == "http://cv-embed:11434/api/embed"
        assert not self.trust_env and not self.follow_redirects
        calls.append(json["input"])
        vectors = [[0, 2] + [0] * 382 if "billing" in text else [3, 0] + [0] * 382 for text in json["input"]]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"embeddings": vectors})

    monkeypatch.setattr(httpx.Client, "post", respond)
    p = profile("Built a billing application.")
    card = {
        "anchor": records(p)[0]["id"],
        "project": "Warehouse",
        "implementation": "Implemented filtering for warehouse reports.",
    }
    v = job("Organize inventory by region.", "Software Engineer")
    stats = {}
    for _ in range(2):
        out, added = retrieve(p, v, [], {"a": [card]}, diagnostics=stats)
        assert len(added) == 1 and added[0]["semantic"] == 1.0
        assert out.evidence["cv_scores"][card["implementation"]] == 1.0
    assert stats["mode"] == "hybrid" and len(calls) == 1
    assert all("Jane Doe" not in text for text in calls[0])
    assert VacancyFocus(v).select_experience(
        ["Built a billing application.", card["implementation"]], 1, 500, out.evidence["cv_scores"]
    ) == [1]


@pytest.mark.parametrize("bad", [[], [[1]], [[0] * 384] * 2, "timeout"])
def test_bad_batch_falls_back_without_losing_literal_evidence(monkeypatch, bad):
    def respond(*args, **kwargs):
        if bad == "timeout":
            raise httpx.ReadTimeout("unavailable")
        return httpx.Response(200, request=httpx.Request("POST", emb.ENDPOINT), json={"embeddings": bad})

    monkeypatch.setattr(httpx.Client, "post", respond)
    p = profile("Built a billing application.")
    other = profile("Indexed PostgreSQL tables for reporting.", key="b")
    stats = {}
    out, hits = retrieve(p, job("PostgreSQL required."), [other], {}, diagnostics=stats)
    assert hits and "PostgreSQL" in out.resume_text
    assert stats["mode"] == "topics" and "fallback" in stats


def test_invalid_vector_not_used():
    for x in ([0] * 384, [float("nan")] * 384, [float("inf")] * 384, [1] * 383):
        with pytest.raises(ValueError):
            emb._unit(x)
