import json

import httpx
import pytest
from test_vacancy_cv import cv_setup  # noqa: F401

from jobpilot import cv_synthesizer as synth
from jobpilot.config import settings
from jobpilot.cv_role import RoleTerm
from jobpilot.models import Candidate

DRAFTS = {
    "a": "Built multi-stage Docker images to keep build tools out of the reporting service runtime.",
    "b": "Configured Docker Compose health checks so integration tests wait for PostgreSQL to accept connections.",
    "c": "Cached dependency layers in Docker builds to avoid reinstalling packages after source changes.",
}
PATH = "/assistant/cv/synthesis"


def test_huihui_scenario_payload_and_truncation(monkeypatch):
    from jobpilot import cv_alternatives as alt

    def reply(url, json, timeout):
        assert json["model"] == "huihui_ai/qwen3.5-abliterated:9b"
        assert json["think"] is False and json["format"]["required"] == ["a", "b", "c"]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"done_reason": "length"})

    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(httpx, "post", reply)
    with pytest.raises(ValueError, match="Incomplete"):
        alt.draft(alt.MODELS[0], {"requirements": {"role":"Developer","ats":[]}, "gaps":[]}, 55)


@pytest.mark.parametrize("timeout", [True, False])
def test_alternatives_are_ranked_cached_and_confirmed(pipeline, monkeypatch, timeout):
    from jobpilot import cv_alternatives as alt

    client, req, source, _, before = pipeline
    monkeypatch.setattr(settings(), "cv_compare_models", True)
    seen = []

    def generate(model, ctx, seconds):
        seen.append(model)
        if timeout and model == alt.MODELS[0]:
            raise httpx.ReadTimeout("busy")
        if model == alt.MODELS[0]:
            return [
                "Configured Docker health checks to restart failed containers when a probe fails.",
                DRAFTS["a"],
            ]
        return [
            DRAFTS["a"],
            "Configured Docker Compose health checks so Python integration tests wait for PostgreSQL to accept connections.",
        ]

    monkeypatch.setattr(alt, "draft", generate)
    body = {**req, "compare": True, "budget": 90}
    assert not client.post(PATH, json={**body, "budget": 0}).json()["models"]
    assert not seen
    result = client.post(PATH, json=body).json()
    assert seen == list(alt.MODELS)
    assert client.post(PATH, json=body).json()["cached"]
    assert len(seen) == 2
    assert len(result["proposals"]) == 2
    item = result["proposals"][0]
    assert "Docker" in item["covers"] and "PostgreSQL" in item["text"]
    body["skill"] = item["skill"]
    assert item["text"] not in before["preview_text"]
    auto = client.post("/assistant/cv",json={**source,"auto_cases":True,"experience_edits":[]}).json()
    assert item["text"] in auto["preview_text"]
    assert auto["auto_count"] == sum(bool(p["match"]) for p in result["proposals"])
    assert client.post(PATH + "/confirm", json=approval(body, result)).status_code == 200
    assert item["text"] in client.post("/assistant/cv", json=source).json()["preview_text"]


@pytest.fixture
def pipeline(request, monkeypatch):
    client, resume, _, vacancy = request.getfixturevalue("cv_setup")
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(settings(), "cv_model_name", "qwen3.5:9b")
    monkeypatch.setattr(settings(), "cv_public_research", False)
    monkeypatch.setattr("jobpilot.cv_cache.suggest_experience", lambda *a, **kw: ([], ""))
    calls = []

    def respond(url, json, timeout):
        assert url == "http://model.test/api/chat"
        assert json["model"] == "qwen3.5:9b" and json["think"] is False
        prompt = json["messages"][0]["content"]
        step = next(s for s in synth.STEPS if "Stage " + s + "." in prompt)
        if step == "research":
            assert "Jane" not in str(json) and "Acme" not in str(json)
        calls.append(step)
        answer = {
            "research": {"brief": "Separate the build stage from the runtime image."},
            "scenarios": DRAFTS,
            "mapping": {"a": 0, "b": -1, "c": 0},
            "writing": DRAFTS,
        }[step]
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"message": {"content": encode(answer)}}
        )

    encode = json.dumps
    monkeypatch.setattr(httpx, "post", respond)
    data = {"vacancy_url": vacancy.canonical_url, "resume_id": resume.id}
    preview = client.post("/assistant/cv", json=data).json()
    run = preview["pipeline"]
    assert "Docker" in run["gaps"]
    payload = {"run_id": run["id"], "skill": "Docker"}
    return client, payload, data, calls, preview


def finish(client, request):
    for expected in ("scenarios", "mapping", "writing", None):
        response = client.post(PATH, json=request)
        assert response.status_code == 200, response.text
        assert response.json()["next"] == expected
    return response.json()


def approval(request, result):
    item = result["proposals"][0]
    return {
        **request,
        "proposal_id": item["id"],
        "anchor": item["match"]["id"],
        "project": "Reporting service",
        "text": item["text"],
        "confirmed": True,
    }


def test_auto_assembly_download_does_not_mutate_profile(db, pipeline):
    from hashlib import sha256
    from copy import deepcopy
    client, req, source, _, before = pipeline
    original = deepcopy(db.get(Candidate,1).facts)
    proposals = finish(client,req)["proposals"]
    payload = {**source,"auto_cases":True,"experience_edits":before["experience_edits"]}
    report = client.post("/assistant/cv",json=payload).json()
    assert report["auto_count"] >= 1
    for item in proposals:
        if item["match"]:
            assert item["text"] in report["preview_text"]
    assert db.get(Candidate,1).facts == original
    refreshed = client.post("/assistant/cv", json={**payload, "refresh_cases": True})
    assert refreshed.status_code == 200
    for item in proposals:
        if item["match"]:
            assert item["text"] not in refreshed.json()["preview_text"]
    download = {**payload,"case_snapshot":report["pipeline"]["id"],"document_sha256":report["document_sha256"]}
    pdf = client.post("/assistant/cv/file",json=download)
    assert pdf.status_code == 200, pdf.text[:100]
    assert sha256(pdf.content).hexdigest() == report["document_sha256"]
    assert client.post("/assistant/cv/file",json={**download,"case_snapshot":"0"*64}).status_code==409


def test_four_stages_and_explicit_approval_survive_pdf(db, pipeline):
    client, req, source, calls, before = pipeline
    original = db.get(Candidate, 1).facts.copy()
    result = finish(client, req)
    assert len(result["scenarios"]) == 3 and len(result["proposals"]) == 3
    assert result["proposals"][1]["match"] is None
    assert client.post(PATH, json=req).json()["cached"]
    assert calls == list(synth.STEPS)
    draft = approval(req, result)
    assert draft["text"] not in before["preview_text"]
    assert db.get(Candidate, 1).facts == original
    assert client.post(PATH + "/confirm", json={**draft, "confirmed": False}).status_code == 422
    assert client.post(PATH + "/confirm", json={**draft, "anchor": "a" * 24}).status_code == 409
    assert client.post(PATH + "/confirm", json={**draft, "proposal_id": "b" * 64}).status_code == 409
    assert client.post(PATH + "/confirm", json=draft).status_code == 200
    assert client.post(PATH + "/confirm", json=draft).status_code == 409
    report = client.post("/assistant/cv", json=source).json()
    assert "Docker" not in report["pipeline"]["gaps"]
    assert report["preview_text"].count(draft["text"]) == 1
    assert "Built Python APIs using PostgreSQL." in report["preview_text"]
    body = {**source, "document_sha256": report["document_sha256"], "experience_edits": []}
    assert client.post("/assistant/cv/file", json=body).status_code == 200
    assert calls == list(synth.STEPS)
    assert len(db.get(Candidate, 1).facts["resumes"][source["resume_id"]]["experience_cards"]) == 1


def test_synthesis_auth_and_corrupt_model(db, pipeline, monkeypatch):
    client, req, _, calls, _ = pipeline
    assert client.post(PATH, json={**req, "skill": "Fake"}).status_code == 422
    monkeypatch.setattr(settings(), "auth_required", True)
    assert client.post(PATH, json=req).status_code == 401
    assert client.post("/telegram-mini/assistant/cv/synthesis", json=req).status_code == 401
    monkeypatch.setattr(settings(), "auth_required", False)
    assert client.post(PATH, json=req).json()["next"] == "scenarios"
    with monkeypatch.context() as m:
        m.setattr(
            httpx,
            "post",
            lambda *a, **k: httpx.Response(
                200, request=httpx.Request("POST", "http://test"), json={"message": {"content": "{}"}}
            ),
        )
        assert client.post(PATH, json=req).status_code == 503
    assert client.post(PATH, json=req).json()["next"] == "mapping"
    assert calls == ["research", "scenarios"]


@pytest.mark.parametrize(
    "bad",
    [
        "Built multi-stage Docker images to reduce the size of the reporting service by 97%.",
        "Built multi-stage Docker images that could make internal reporting more efficient.",
        "Cached API requests using Axios and packaged them into Docker images for reporting.",
        "Built multi-stage images to keep build tools out of the reporting service runtime.",
        DRAFTS["a"],
    ],
)
def test_review_rejects_fabrication_wrong_mechanisms_and_duplicates(bad):
    with pytest.raises(ValueError):
        synth.check_text(
            bad, RoleTerm("Docker", "Docker", "", "required"), {"projects": [{"text": DRAFTS["a"]}]}
        )


def test_review_prevents_anachronism_and_editorial_leaks():
    assert synth.technical_error("Utilized JavaScript's useMemo hook to cache dashboard results.")
    assert not synth.technical_error("Applied React's useMemo hook to cache dashboard results.")
    assert (
        synth.clean_draft("Built **React**’s useMemo hook to cache results.")
        == "Applied React's useMemo hook to cache results."
    )
    assert synth.technical_error("Built Docker health checks to restart failed containers.")
    assert synth.unsupported_promise(
        "Configured Redis Streams consumer groups, ensuring no past messages are replayed or lost."
    )
    assert synth.unsupported_promise("Guaranteed exactly-once delivery using Redis Streams.")
    assert not synth.unsupported_promise(
        "Tracked pending events and retried failed jobs using Redis Streams."
    )
    assert synth.clean_draft(
        "Built Redis cache-aside read with TTL for CRM reports for the CRM project."
    ) == ("Implemented cache-aside reads in Redis with a TTL for CRM reports.")
    assert synth.clean_draft(
        "Built multi-stage Docker builds to copy compiled Python artifacts from builder stage "
        "into final production image efficiently."
    ) == (
        "Configured multi-stage Docker builds to copy compiled Python artifacts from the builder stage "
        "into the final production image."
    )
    assert synth.technical_error("Configured Docker health checks to route traffic to available replicas.")
    assert not synth.technical_error("Configured Docker health checks to probe the readiness endpoint.")
    assert not synth.compatible("jan 2018 dec 2021", {"MCP"})
    assert not synth.compatible("2018 2015", {"Docker"})
    assert synth.compatible("jan 2024 present", {"MCP"})
    assert synth.clean_draft(DRAFTS["a"] + " Target: Example CRM project.") == DRAFTS["a"]
    assert synth.technical_error("Deploy through registries like AWS EC2.")
    assert synth.technical_error("Compiled React into Python bytecode.")
    assert synth.technical_error("Configured Docker volumes to mount host directories.")


def test_research_reuse_across_vacancies_and_private_mapping():
    t = RoleTerm("Redis", "Redis", "Redis required", "required")
    ctx = {"requirements": {"role": "Backend"}, "sha": "a"}
    a, b, c, d = synth.keys(ctx, t)
    other = synth.keys({**ctx, "requirements": {"role": "Platform"}}, t)
    assert a == other[0] and b != other[1]
    other = synth.keys({**ctx, "sha": "b"}, t)
    assert other[:2] == [a, b] and c != other[2] and d != other[3]


@pytest.mark.parametrize("failure", [False, True])
def test_only_ideas_use_specialist_and_local_fallback(pipeline, monkeypatch, failure):
    client, req, _, calls, _ = pipeline
    original = httpx.post
    models = []

    def post(url, json, timeout):
        models.append(json["model"])
        if json["model"] == "gemma3:12b":
            if failure:
                raise httpx.ConnectError("not available")
            assert "think" not in json
            json = {**json, "model": "qwen3.5:9b", "think": False}
        return original(url, json=json, timeout=timeout)

    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(settings(), "cv_scenario_model", "gemma3:12b")
    assert len(finish(client, req)["proposals"]) == 3
    assert calls == list(synth.STEPS)
    assert models == ["qwen3.5:9b", "gemma3:12b"] + ["qwen3.5:9b"] * (3 if failure else 2)


def test_task_in_separate_sentence_reaches_scenarios(monkeypatch):
    from test_tailoring import job

    from jobpilot.cv_pipeline import requirements

    req = requirements(
        job(
            "React required. Build CRM filters and prevent stale responses from overwriting results.",
            "Frontend Engineer",
        )
    )
    term = RoleTerm("React", "React", "React required.", "required")
    assert "stale responses" in synth.relevant_tasks(term, req)[0]
    monkeypatch.setattr(
        synth,
        "infer",
        lambda *a: {
            "a": "Implemented React code splitting to deliver data subsets for dashboard widgets.",
            "b": "Implemented React error boundaries to contain chart failures in the dashboard.",
            "c": "Configured React lazy loading for secondary dashboard pages.",
        },
    )
    options = synth.scenarios(term, req, {"brief": "Code splitting"})
    assert "stale responses" in options["a"]
    assert synth.technical_error("Configured React code splitting to avoid database query interference.")
    assert synth.technical_error(
        "Implemented React memoization while permitting concurrent network requests."
    )
    assert synth.technical_error(
        "Implemented React code splitting to deliver data subsets for dashboard widgets."
    )


def test_repair_before_mapping_and_no_arbitrary_public_queries(monkeypatch):
    from jobpilot import cv_studies

    assert cv_studies.collect("Sensitive project name", True) == []
    monkeypatch.setattr(
        synth, "infer", lambda *a: {**DRAFTS, "a": "Configured Docker volumes to mount host directories."}
    )
    result = synth.scenarios(
        RoleTerm("Docker", "Docker", "", "required"),
        {"role": "API", "architecture": [], "domain": [], "ats": ["Docker"]},
        {"brief": "Docker"},
    )
    assert len(result) == 3 and "host directories" not in result["a"]
    assert result["b"] == DRAFTS["b"]
