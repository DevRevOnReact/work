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
    data = {"vacancy_url": vacancy.canonical_url, "resume_id": resume.id, "huihui_only": True, "refresh_cases": True}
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
    newer = client.post("/assistant/cv", json=data).json()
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


def test_chat_edits_are_cumulative_and_download_is_exact(request, monkeypatch):
    client, resume, _, vacancy = request.getfixturevalue("cv_setup")
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(cv_direct, "generate", lambda *args: [])
    source = {"vacancy_url": vacancy.canonical_url, "resume_id": resume.id, "huihui_only": True}
    report = client.post("/assistant/cv", json=source).json()
    calls = []

    def answer(url, json, timeout):
        assert json["model"] == cv_direct.MODEL
        assert "Jane Doe" not in str(json)
        data = loads(json["messages"][1]["content"])
        calls.append(data)
        index = next(i for i, row in data["lines"].items() if row["section"] == "Experience")
        change = {"index": int(index), "text": data["request"]}
        if data["request"] == "header":
            change["index"] = 0
        payload = {"message": "Готово", "changes": [change] if data["request"] != "why" else []}
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": dumps(payload)}})

    from json import dumps, loads
    monkeypatch.setattr(httpx, "post", answer)

    def version(r):
        return {**source, "case_snapshot": r["pipeline"]["id"], "document_sha256": r["document_sha256"]}

    path = "/assistant/cv/chat"
    assert client.post(path, json={**version(report), "instruction": "bad", "document_sha256": "0"*64}).status_code == 409
    assert not calls
    for invalid in ["header", "Added 99 projects"]:
        assert client.post(path, json={**version(report), "instruction": invalid}).status_code == 422
    first = "Developed Python APIs using PostgreSQL."
    second = "Created Python APIs with PostgreSQL."
    one = client.post(path, json={**version(report), "instruction": first})
    assert one.status_code == 200, one.text[:300]
    assert first in one.json()["preview_text"]
    two = client.post(path, json={**version(one.json()), "instruction": second}).json()
    assert calls[-1]["previous"][0]["request"] == first
    assert two["chat"]["changes"] == [{"before": first, "after": second}]
    assert second in two["preview_text"]
    question = client.post(path, json={**version(two), "instruction": "why"}).json()
    assert question["chat"]["changes"] == []
    assert len(calls) == 5
    for item in (report, one.json(), two, question):
        pdf = client.post("/assistant/cv/file", json=version(item))
        assert sha256(pdf.content).hexdigest() == item["document_sha256"]
    assert len(calls) == 5


def test_gap_cases_are_individual_even_for_one_requirement_line():
    vacancy = job("Requirements: Kafka, Linux, MongoDB, MySQL.", "Software Engineer - Data Infrastructure")
    blocks = [Block("heading", "Experience"), Block("subheading", "Acme"),
              Block("bullet", "Built reporting APIs for CRM transactions.")]
    groups = cv_direct.gap_assignments(vacancy, requirements(vacancy), blocks, {})
    assert {g["gap"] for g in groups} == {"Kafka", "Linux", "MongoDB", "MySQL"}
    assert all(g["skills"] == [g["gap"]] and g["match"]["employer"] == "Acme" for g in groups)
    blocks.extend([Block("heading", "Technical Skills"), Block("text", "Data | MySQL, MongoDB")])
    groups = cv_direct.gap_assignments(vacancy, requirements(vacancy), blocks, {})
    assert {g["gap"] for g in groups} == {"Kafka", "Linux"}


def test_core_skills_across_resumes_survive_alignment_without_inventing_alternatives():
    from jobpilot import cv_alignment, cv_stack
    from jobpilot.domain import Profile

    vacancy = job("Requirements: PostgreSQL or MySQL. Linux required.", "Backend Engineer")
    base = Profile(resume_text="Skills\nPostgreSQL")
    extra = Profile(resume_text="Skills\nLinux, Java")
    base.evidence["cv_stack"] = cv_stack.confirmed(vacancy, [base, extra])
    blocks = [Block("heading", "Experience"), Block("subheading", "Acme"),
              Block("bullet", "Built reporting APIs for CRM transactions.")]
    text = "\n".join(b.text for b in cv_alignment.align(blocks, base, vacancy))
    assert "PostgreSQL" in text and "Linux" in text
    assert "MySQL" not in text and "Java" not in text
    assert not cv_stack.gaps(vacancy, text)
