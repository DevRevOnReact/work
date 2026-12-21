"""Run compound revisions, including degraded model responses, through the real PDF endpoints."""

import hashlib
from io import BytesIO

import httpx
import pytest
from pypdf import PdfReader
from test_tailoring import add_resume
from test_vacancy_cv import cv_setup  # noqa: F401

from jobpilot.config import settings
from jobpilot.cv_pdf import Block
from jobpilot.cv_revision import organize, parse

TITLE = "Senior Python Engineer | AI, RAG & Data Integration"
REQUEST = f"""### **Что исправить**
**Заголовок:** {TITLE}

**Основной акцент:** Python, asyncio, FastAPI, LangGraph, MCP, pgvector, PostgreSQL, Redis, Kubernetes, Linux, pytest и распределённые системы. Раскрыть реальное применение этих технологий в соответствующих проектах.

**Вердикт:** генератор добавляет ключевые слова, но одновременно удаляет полезный опыт и создаёт дубли.
Лучше адаптировать Universal, сохраняя сильные стороны исходника. Главным препятствием останется требование 7+ лет опыта."""
CHAT = "/assistant/cv/chat"


def version(source, report):
    return {
        **source,
        "huihui_only": True,
        "case_snapshot": report["pipeline"]["id"],
        "document_sha256": report["document_sha256"],
    }


def test_timeout_compound_edit_keeps_tenure_and_survives_next_edit_and_download(
    db, request, tmp_path, monkeypatch
):
    client, _, _, vacancy = request.getfixturevalue("cv_setup")
    measured = "Reduced dashboard load time by 38% through code splitting in React."
    detail = "Cached invoice totals in Redis to avoid repeated database reads."
    resume = add_resume(
        db,
        tmp_path,
        "Jane Doe\nSoftware Engineer\nSummary\n5.72 years in software engineering.\n"
        f"Experience\nStudio | Developer\nJan 2022 - Present\n• {measured}\n• {detail}\n"
        "• Built Python reporting APIs using FastAPI and PostgreSQL.\nEducation\nSchool 2014-2018",
        "Universal.txt",
        monkeypatch,
    )
    db.commit()
    source = {"resume_id": resume.id, "vacancy_url": vacancy.canonical_url, "all_resumes": True}
    initial = client.post("/assistant/cv", json={**source, "base_only": True}).json()
    assert "5+ years" in initial["preview_text"]
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    calls = []

    def timeout(url, json, timeout):
        assert timeout.read <= 35
        assert "Jane Doe" not in str(json)
        calls.append(url)
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx, "post", timeout)
    response = client.post(CHAT, json={**version(source, initial), "instruction": REQUEST})
    assert response.status_code == 200, response.text[:400]
    proposal = response.json()
    text = proposal["preview_text"]
    assert len(calls) == 1
    assert TITLE in text and "5+ years" in text and "7+ years" not in text
    assert measured in text and detail in text
    assert "LangGraph" not in text and "Kubernetes" not in text
    assert proposal["vacancy"] == initial["vacancy"]
    assert any(c["after"] == TITLE for c in proposal["chat"]["changes"])
    assert "7+" in proposal["chat"]["message"] and "LangGraph" in proposal["chat"]["message"]
    index = next(i for i, b in enumerate(proposal["blocks"]) if b["text"] == detail)
    edited = client.post(
        CHAT,
        json={
            **version(source, proposal),
            "instruction": detail.replace("avoid", "prevent"),
            "block_edit": {"action": "edit", "indices": [index]},
        },
    ).json()
    assert TITLE in edited["preview_text"] and "prevent repeated" in edited["preview_text"]
    for report in (initial, proposal, edited):
        pdf = client.post("/assistant/cv/file", json=version(source, report))
        assert hashlib.sha256(pdf.content).hexdigest() == report["document_sha256"]
        rendered = " ".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
        assert (TITLE in rendered) == (report != initial)
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("instruction", "title"),
    [
        ("Замени заголовок на «Product Designer | Mobile & Web»", "Product Designer | Mobile & Web"),
        ("Set the headline to Data Engineer | ETL & Cloud", "Data Engineer | ETL & Cloud"),
        ("**Title:** Staff Node.js Engineer", "Staff Node.js Engineer"),
    ],
)
def test_literal_headline_is_instant_without_model(request, instruction, title):
    client, resume, _, job = request.getfixturevalue("cv_setup")
    source = {"resume_id": resume.id, "vacancy_url": job.canonical_url}
    initial = client.post("/assistant/cv", json={**source, "base_only": True}).json()
    edited = client.post(CHAT, json={**version(source, initial), "instruction": instruction}).json()
    assert next(b["text"] for b in edited["blocks"] if b["kind"] == "role") == title
    assert (
        edited["preview_text"].split("Experience\n")[-1] == initial["preview_text"].split("Experience\n")[-1]
    )


def test_recover_scoped_evidence_deduplicate_and_prioritize_an_unfamiliar_tool():
    short = "Built nightly invoice imports with dbt."
    important = short + " Reduced processing time by 32%."
    extra = "Tested customer import rules with dbt before publishing the daily report."
    different = "Configured account access for the support dashboard."
    other = "Deployed dbt models for logistics teams."
    blocks = [
        Block("heading", "Experience"),
        Block("subheading", "Studio"),
        Block("meta", "2022 - 2024"),
        Block("bullet", different),
        Block("bullet", short),
        Block("bullet", important),
    ]
    evidence = [
        {"employer": "Studio", "period": "2022 2024", "text": extra},
        {"employer": "Studio", "period": "2020 2021", "text": other},
        {"employer": "Different", "period": "2022 2024", "text": other},
    ]
    brief = parse("Highlight dbt. Remove duplicates and keep original achievements.")
    result = organize(blocks, brief, evidence, restore=3)
    assert [b.text for b in result[3:]] == [important, extra, different]
    assert organize(result, brief, evidence, restore=3) == result


def test_model_can_rewrite_summary_and_experience_together_despite_one_bad_edit(request, monkeypatch):
    client, resume, _, job = request.getfixturevalue("cv_setup")
    source = {"resume_id": resume.id, "vacancy_url": job.canonical_url}
    initial = client.post("/assistant/cv", json={**source, "base_only": True}).json()
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    bullet = "Developed Python APIs using PostgreSQL."
    opening = initial["preview_text"].split("Summary\n")[1].split(". ")[0]
    summary = opening + ". I build Python APIs with PostgreSQL."

    def answer(url, json, timeout):
        from json import dumps, loads

        lines = loads(json["messages"][1]["content"])["lines"]
        indices = {row["section"]: int(i) for i, row in lines.items()}
        changes = [
            {"index": indices["Summary"], "text": summary},
            {"index": 0, "text": "Another Name"},
            {"index": indices["Experience"], "text": bullet},
        ]
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"message": {"content": dumps({"message": "Готово", "changes": changes})}},
        )

    monkeypatch.setattr(httpx, "post", answer)
    result = client.post(CHAT, json={**version(source, initial), "instruction": "Перепиши Summary и опыт."})
    assert result.status_code == 200, result.text
    report = result.json()
    assert "Another Name" not in report["preview_text"]
    assert {c["after"] for c in report["chat"]["changes"]} >= {bullet, summary}
    assert "Пропущено" in report["chat"]["message"]


def test_focus_allows_concrete_model_rewrites_and_rejects_unsupported_skills(request, monkeypatch):
    client, resume, _, job = request.getfixturevalue("cv_setup")
    source = {"resume_id": resume.id, "vacancy_url": job.canonical_url}
    initial = client.post("/assistant/cv", json={**source, "base_only": True}).json()
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    achievement = "Developed Python APIs backed by PostgreSQL."

    def answer(url, json, timeout):
        from json import dumps, loads

        data = loads(json["messages"][1]["content"])
        ids = {row["section"]: int(i) for i, row in data["lines"].items()}
        assert data["role"] == "Platform Developer | Data Services"
        reply = {
            "message": "Изменения готовы.",
            "changes": [
                {"index": ids["Summary"], "text": "I deploy APIs to Kubernetes."},
                {"index": ids["Experience"], "text": achievement},
            ],
        }
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"message": {"content": dumps(reply)}}
        )

    monkeypatch.setattr(httpx, "post", answer)
    instruction = (
        "Set the headline to Platform Developer | Data Services. Focus on PostgreSQL and Kubernetes."
    )
    response = client.post(CHAT, json={**version(source, initial), "instruction": instruction})
    assert response.status_code == 200
    report = response.json()
    assert (
        achievement in report["preview_text"]
        and "Platform Developer | Data Services" in report["preview_text"]
    )
    assert "Kubernetes" not in report["preview_text"] and "Kubernetes" in report["chat"]["message"]


def test_failed_model_still_shortens_summary_and_preserves_source(request, monkeypatch):
    client, resume, _, job = request.getfixturevalue("cv_setup")
    source = {"resume_id": resume.id, "vacancy_url": job.canonical_url}
    initial = client.post("/assistant/cv", json={**source, "base_only": True}).json()
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kwargs: httpx.Response(
            200, request=httpx.Request("POST", url), json={"message": {"content": "{"}}
        ),
    )
    response = client.post(
        CHAT, json={**version(source, initial), "instruction": "Сократи Summary до одного предложения"}
    )
    assert response.status_code == 200
    revised = response.json()
    assert (
        revised["chat"]["changes"][0]["after"]
        == initial["preview_text"].split("Summary\n")[1].split(". ")[0] + "."
    )
    assert (
        revised["preview_text"].split("Experience\n")[1] == initial["preview_text"].split("Experience\n")[1]
    )


def test_questions_and_negations_do_not_turn_into_edit_commands():
    for question in (
        "Как заменить заголовок на Data Analyst?",
        "How can I highlight SQL?",
        "Не делай акцент на Java",
    ):
        assert not parse(question).local
    assert not parse("Заголовок: Lead Engineer with 12+ years").title
    assert not parse("Заголовок: https://example.org").title
