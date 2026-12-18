"""One vacancy, verified variants, multi-row feedback and exact PDF replay."""

import hashlib

import httpx
import pytest
from test_tailoring import add_resume
from test_vacancy_cv import cv_setup  # noqa: F401

from jobpilot.config import settings
from jobpilot.cv_feedback import feedback_topics, unverified_number
from jobpilot.models import SavedSearch

REPORT = """| Требование | Оценка |
| --- | --- |
| React и TypeScript | 9/10 |
| Next.js 16, Cache Components, PPR | Недостаточно раскрыто |
| RSC и Server Actions | Недостаточно раскрыто |
| Web Security | Недостаточно раскрыто |
| Code Review | 9/10 |"""
TOPICS = ["Next.js 16, Cache Components, PPR", "RSC и Server Actions", "Web Security"]
SAMPLES = [
    "Implemented PPR with Cache Components in Next.js 16 for the checkout dashboard. A cached catalog forms the static shell while account totals stream through Suspense.",
    "Rendered checkout forms with RSC and submitted changes through Server Actions. The server validates each order before updating the dashboard.",
    "Protected checkout dashboard updates against CSRF by checking request origins. Rejected submissions leave the stored order unchanged.",
]


def test_feedback_rows():
    assert feedback_topics(REPORT) == TOPICS
    assert feedback_topics("\n".join(t + " Not sufficiently explored" for t in TOPICS)) == TOPICS
    assert feedback_topics("Что недостаточно раскрыто?") == []
    assert feedback_topics("Сократи Summary") == []
    assert not unverified_number("Built a checkout with Next.js 16.", "Next.js 16, PPR")
    assert unverified_number("Shipped 16 products.", "Next.js 16")
    assert unverified_number("Reduced latency by 35%.", "Next.js 16")


def test_combine_before_overrides_without_changing_employer_or_period(db, request, tmp_path, monkeypatch):
    client, base, _, job = request.getfixturevalue("cv_setup")
    for i, (name, employer, detail) in enumerate(
        [
            (
                "Jane Doe",
                "Acme | Developer\n2020-2025",
                "Configured Docker images with multi-stage builds for Python services.",
            ),
            (
                "Jane Doe",
                "Nova | Developer\nJan 2017 - Mar 2019",
                "Deployed Kubernetes workloads with readiness probes for Python workers.",
            ),
            ("Jane Doe", "Acme 2013-2014", "Managed unsupported Docker clusters in Stockholm."),
            ("Mary Smith", "Acme 2020-2025", "Administered Kubernetes clusters in Rotterdam."),
        ]
    ):
        add_resume(
            db,
            tmp_path,
            f"{name}\nEngineer\nExperience\n{employer}\n• {detail}",
            f"other{i}.txt",
            monkeypatch,
        )
    db.commit()
    src = {"vacancy_url": job.canonical_url, "resume_id": base.id, "all_resumes": True, "base_only": True}
    result = client.post("/assistant/cv", json=src)
    assert result.status_code == 200, result.text
    report = result.json()
    text = report["preview_text"]
    assert report["pipeline"]["retrieval"]["resumes"] == 5
    assert "multi-stage builds" in text and "readiness probes" in text, text
    assert (
        text.index("Acme")
        < text.index("multi-stage builds")
        < text.index("Nova")
        < text.index("readiness probes")
    )
    assert "Stockholm" not in text and "Rotterdam" not in text
    pdf = client.post(
        "/assistant/cv/file",
        json={**src, "base_only": False, "huihui_only": True, "document_sha256": report["document_sha256"]},
    )
    assert hashlib.sha256(pdf.content).hexdigest() == report["document_sha256"]


@pytest.mark.parametrize("partial", [False, True])
def test_scoped_chat_scenarios_survive_follow_up_and_pdf(db, request, tmp_path, monkeypatch, partial):
    client, _, _, job = request.getfixturevalue("cv_setup")
    resume = add_resume(
        db,
        tmp_path,
        "Jane Doe\nEngineer\nExperience\nShop | Developer\nJan 2023 - Present\n"
        "• Built the checkout dashboard for sales teams with React and TypeScript.",
        "checkout.txt",
        monkeypatch,
    )
    saved = db.query(SavedSearch).first()
    saved.results = [
        {
            **saved.results[0],
            "title": "Web Engineer",
            "description": "Responsibilities\nBuild checkout flows for returning users.\nRequirements\nNext.js 16, Cache Components, PPR.\n"
            "RSC and Server Actions.\nWeb Security.\nBenefits\nFree bananas.",
        }
    ]
    db.commit()
    src = {"resume_id": resume.id, "vacancy_url": job.canonical_url, "all_resumes": True}
    initial = client.post("/assistant/cv", json={**src, "base_only": True}).json()

    def version(report):
        return {
            **src,
            "huihui_only": True,
            "case_snapshot": report["pipeline"]["id"],
            "document_sha256": report["document_sha256"],
        }

    calls = []

    def post(url, json, timeout):
        from json import dumps, loads

        payload = loads(json["messages"][1]["content"])
        calls.append(payload)
        assert "checkout flows" in str(payload["vacancy_tasks"])
        assert "bananas" not in str(payload) and "Jane Doe" not in str(payload)
        if "assignments" in payload:
            result = {}
            for key, task in payload["assignments"].items():
                assert "checkout" in task["workflow"]
                topic = task["focus"][0]
                result[key] = (
                    "I master PPR rendering."
                    if partial and topic == TOPICS[0]
                    else SAMPLES[TOPICS.index(topic)]
                )
        else:
            assert SAMPLES[1] in str(payload["lines"])
            assert payload["previous"][0]["request"].startswith("| Требование")
            result = {"message": "Проверил", "changes": []}
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"message": {"content": dumps(result)}}
        )

    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(httpx, "post", post)
    response = client.post("/assistant/cv/chat", json={**version(initial), "instruction": REPORT})
    assert response.status_code == 200, response.text
    edited = response.json()
    assert len(calls[0]["assignments"]) == 3
    assert edited["chat"]["missing"] == (TOPICS[:1] if partial else [])
    if partial:
        assert len(calls) == 2 and len(calls[1]["assignments"]) == 1
    assert [c["after"] for c in edited["chat"]["changes"]] == SAMPLES[int(partial) :]
    assert "master PPR" not in edited["preview_text"]
    initial_skills = initial["preview_text"].split("Technical Skills\n")[1]
    assert "Next.js" not in initial_skills
    assert "React" in initial_skills and "TypeScript" in initial_skills
    summary, rest = edited["preview_text"].split("Experience\n", 1)
    skills = rest.split("Technical Skills\n")[1]
    assert ("Next.js 16" in skills) == (not partial)
    assert ("partial prerendering" in summary) == (not partial)
    assert "Server Actions" in skills and "RSC" in skills
    for bullet in SAMPLES[int(partial) :]:
        assert bullet in edited["preview_text"].split("Experience\n", 1)[1]
    later = client.post(
        "/assistant/cv/chat", json={**version(edited), "instruction": "Что изменилось?"}
    ).json()
    assert later["preview_text"] == edited["preview_text"]
    for r in (initial, edited, later):
        file = client.post("/assistant/cv/file", json=version(r))
        assert hashlib.sha256(file.content).hexdigest() == r["document_sha256"]


def test_automatic_generation_uses_another_resume_and_vacancy_duties(db, request, tmp_path, monkeypatch):
    """One workflow can address more than the first matching tool."""
    from json import dumps, loads

    client, base, _, job = request.getfixturevalue("cv_setup")
    add_resume(
        db,
        tmp_path,
        "Jane Doe\nEngineer\nExperience\nAcme 2020-2025\n"
        "• Implemented retries for failed invoice payments with idempotency keys.",
        "billing.txt",
        monkeypatch,
    )
    saved = db.query(SavedSearch).first()
    saved.results = [
        {
            **saved.results[0],
            "title": "Payments Engineer",
            "description": "Responsibilities\nPrevent duplicate invoice payments.\nRequirements\n"
            "Handle retries for failed payments with idempotency keys.\nBenefits\nTeam lunches.",
        }
    ]
    db.commit()
    calls = []
    case = (
        "Protected invoice payments by persisting an idempotency key before retrying a failed charge. "
        "Repeated requests return the stored result rather than charging the customer again."
    )

    def post(url, json, timeout):
        payload = loads(json["messages"][1]["content"])
        calls.append(payload)
        assert "Jane Doe" not in str(payload) and "Team lunches" not in str(payload)
        tasks = payload["assignments"]
        result = {key: case for key, row in tasks.items() if "invoice" in row["workflow"]}
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"message": {"content": dumps(result)}}
        )

    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(httpx, "post", post)
    src = {"vacancy_url": job.canonical_url, "resume_id": base.id, "huihui_only": True, "all_resumes": True}
    report = client.post("/assistant/cv", json=src).json()
    assert "Prevent duplicate invoice payments." in calls[0]["vacancy_tasks"]
    assert "idempotency keys" in str(calls[0]["assignments"])
    assert report["auto_count"] == 1 and case in report["preview_text"], report["preview_text"]
    before = len(calls)
    pdf = client.post(
        "/assistant/cv/file",
        json={**src, "case_snapshot": report["pipeline"]["id"], "document_sha256": report["document_sha256"]},
    )
    assert len(calls) == before and hashlib.sha256(pdf.content).hexdigest() == report["document_sha256"]
