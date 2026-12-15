import json
from hashlib import sha256

import httpx
import pytest
from test_tailoring import job
from test_vacancy_cv import cv_setup  # noqa: F401

from jobpilot import cv_api, cv_direct, cv_pipeline
from jobpilot.config import settings
from jobpilot.cv_pdf import Block
from jobpilot.cv_pipeline import requirements


@pytest.mark.parametrize(
    "role,task",
    [
        ("Product Designer", "Design a responsive checkout flow with keyboard navigation."),
        ("Agentic Engineer", "Build retrieval agents with citations and tool calls."),
        ("Sales Operations", "Reconcile regional subscriptions in BrightLedger."),
        ("Site Reliability Engineer", "Operate Kubernetes clusters and deploy Helm charts."),
        ("Signal Engineer", "Calibrate FluxDSP."),
    ],
)
def test_open_vocabulary(role, task):
    vacancy = job("About us\nWe sell bananas.\nResponsibilities\n" + task + "\nBenefits\nFree lunch.", role)
    blocks = [
        Block("heading", "Experience"),
        Block("subheading", "Acme"),
        Block("bullet", "Managed service delivery for customers."),
    ]
    groups = cv_direct.assignments(vacancy, requirements(vacancy), blocks)
    assert groups[0]["targets"] == [task]
    assert groups[0]["match"]["employer"] == "Acme"


def test_huihui_only_roundtrip_without_knowledge_base(request, monkeypatch):
    client, resume, _, vacancy = request.getfixturevalue("cv_setup")

    def forbidden(*a, **kw):
        pytest.fail("Unselected knowledge source or model")

    for module, name in [
        (cv_pipeline, "retrieve"),
        (cv_pipeline, "compose_cases"),
        (cv_api, "resume_contexts"),
        (cv_api, "experience_for"),
    ]:
        monkeypatch.setattr(module, name, forbidden)
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    calls = []
    seeds = iter([111, 222])
    monkeypatch.setattr(cv_direct.secrets, "randbits", lambda bits: next(seeds))
    prompts = []

    def answer(url, json, timeout):
        calls.append(json["model"])
        prompts.append((json["options"]["seed"], json["messages"][0]["content"]))
        assert "Jane Doe" not in str(json)
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": encoded}})

    text = "Built Docker images for Python APIs with PostgreSQL integration tests. Failed migrations stop the release before the application starts."
    encoded = json.dumps({"case_0": text})
    monkeypatch.setattr(httpx, "post", answer)
    data = {"vacancy_url": vacancy.canonical_url, "resume_id": resume.id, "huihui_only": True}
    first = client.post("/assistant/cv", json=data)
    assert "no-store" in first.headers["cache-control"]
    report = first.json()
    assert report["auto_count"] == 1 and text in report["preview_text"]
    assert not report["pipeline"]["gaps"]
    download = {
        **data,
        "document_sha256": report["document_sha256"],
        "case_snapshot": report["pipeline"]["id"],
    }
    encoded = json.dumps(
        {
            "case_0": "Configured Docker build stages to isolate Python dependencies for PostgreSQL services. Deployment images contain only runtime packages."
        }
    )
    newer = client.post("/assistant/cv", json={**data, "refresh_cases": True, "variation": 1}).json()
    assert newer["auto_count"] == 1
    assert newer["document_sha256"] != report["document_sha256"]
    assert newer["filename"] != report["filename"]
    assert [p[0] for p in prompts] == [111, 222] and prompts[0][1] != prompts[1][1]
    current = client.post(
        "/assistant/cv/file",
        json={
            **download,
            "case_snapshot": newer["pipeline"]["id"],
            "document_sha256": newer["document_sha256"],
        },
    )
    assert sha256(current.content).hexdigest() == newer["document_sha256"]
    pdf = client.post("/assistant/cv/file", json=download)
    assert sha256(pdf.content).hexdigest() == report["document_sha256"]
    assert calls == ["huihui_ai/qwen3.5-abliterated:9b"] * 2
