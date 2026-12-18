from hashlib import sha256

import httpx
from test_tailoring import add_resume, job
from test_vacancy_cv import cv_setup  # noqa: F401

from jobpilot.config import settings
from jobpilot.cv_alignment import align, consistent_summary
from jobpilot.cv_pdf import Block
from jobpilot.domain import Profile


def test_align_uses_only_final_work_and_preserves_actual_versions():
    vacancy = job("Requirements\nReact 19, Next.js 16 and Kubernetes.", "Frontend Engineer")
    source = Profile(skills=["Java", "Docker"], years_experience=6)
    work = "Built React 18 checkout forms with TypeScript and reduced input latency by 24%."
    blocks = [
        Block("name", "Jane Doe"),
        Block("heading", "Summary"),
        Block("text", "I master PPR."),
        Block("heading", "Experience"),
        Block("subheading", "Acme"),
        Block("meta", "Jan 2023 - Aug 2024"),
        Block("bullet", work),
        Block("heading", "Technical Skills"),
        Block("text", "Java, Next.js 16"),
        Block("heading", "Education"),
        Block("text", "School"),
    ]
    current = align(blocks, source, vacancy)
    assert current == align(current, source, vacancy)
    text = "\n".join(b.text for b in current)
    assert work in text and "6 years" in text and "checkout forms" in text.split("Experience")[0]
    assert "React 18" in text.split("Technical Skills")[1] and text.endswith("Education\nSchool")
    assert all(label not in text for label in ["Next.js", "Java", "React 19", "PPR", "Kubernetes"])
    assert not consistent_summary("I use Next.js 16 for checkout.", [work])


def test_chat_protects_actual_achievement_and_replays_pdf(db, request, tmp_path, monkeypatch):
    client, _, _, vacancy = request.getfixturevalue("cv_setup")
    original = "Cached invoice totals in Redis to reduce repeated database reads. Reduced latency by 35%."
    resume = add_resume(
        db,
        tmp_path,
        "Jane Doe\nBackend Engineer\nExperience\nStudio | Developer\nJan 2022 - Present\n• " + original,
        "billing.txt",
        monkeypatch,
    )
    db.commit()
    source = {"resume_id": resume.id, "vacancy_url": vacancy.canonical_url, "all_resumes": True}
    report = client.post("/assistant/cv", json={**source, "base_only": True}).json()
    assert original in report["preview_text"]
    body = {
        **source,
        "huihui_only": True,
        "document_sha256": report["document_sha256"],
        "case_snapshot": report["pipeline"]["id"],
    }
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")

    def respond(url, json, timeout):
        from json import dumps, loads

        data = loads(json["messages"][1]["content"])
        index = next(int(i) for i, r in data["lines"].items() if r["text"] == original)
        result = {"message": "Готово", "changes": [{"index": index, "text": data["request"]}]}
        return httpx.Response(
            200, request=httpx.Request("POST", url), json={"message": {"content": dumps(result)}}
        )

    monkeypatch.setattr(httpx, "post", respond)
    for invalid in [
        "Used Redis for invoices. Reduced latency by 35%.",
        "Cached invoice totals in Redis. Reduced latency by 35 ms.",
        "Cached invoice totals in Redis. Increased latency by 35%.",
    ]:
        assert client.post("/assistant/cv/chat", json={**body, "instruction": invalid}).status_code == 422
    rewrite = "Successfully cached invoice totals in Redis. Reduced latency by 35%."
    response = client.post("/assistant/cv/chat", json={**body, "instruction": rewrite})
    assert response.status_code == 200, response.text
    edited = response.json()
    assert "Successfully" not in edited["preview_text"]
    assert "Cached invoice totals in Redis. Reduced latency by 35%." in edited["preview_text"]
    for version in (report, edited):
        result = client.post(
            "/assistant/cv/file",
            json={
                **body,
                "case_snapshot": version["pipeline"]["id"],
                "document_sha256": version["document_sha256"],
            },
        )
        assert sha256(result.content).hexdigest() == version["document_sha256"]


def test_direct_repairs_wrong_cause_without_dropping_source_metric(monkeypatch):
    from jobpilot import cv_direct
    from jobpilot.cv_assembly import assemble
    from jobpilot.cv_pdf import render_pdf
    from jobpilot.cv_pipeline import requirements

    vacancy = job("Requirements\nValidate incoming checkout responses with Zod and TypeScript.", "Frontend Engineer")
    source = "Reduced checkout latency by 28% through request deduplication in the TypeScript dashboard."
    blocks = [
        Block("heading", "Summary"),
        Block("text", "My work includes checkout."),
        Block("heading", "Experience"),
        Block("subheading", "Shop"),
        Block("meta", "Jan 2023 - Present"),
        Block("bullet", source),
    ]
    seen = []
    wrong = "Validated incoming checkout responses using TypeScript interfaces. Invalid payloads never reach the dashboard."
    correct = (
        "Successfully validated checkout responses with Zod before passing them to TypeScript dashboard components. "
        "Invalid payloads trigger a validation error."
    )

    def answer(url, json, timeout):
        from json import dumps, loads

        task = loads(json["messages"][1]["content"])["assignments"]["case_0"]
        seen.append(task)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"message": {"content": dumps({"case_0": wrong if len(seen) == 1 else correct})}},
        )

    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(httpx, "post", answer)
    generated = cv_direct.generate(vacancy, requirements(vacancy), blocks, {"all_resumes": True})
    assert len(seen) == 2 and "TypeScript" in str(seen[1]["repair"])
    result, _, added = assemble(
        blocks, render_pdf(blocks), generated, align=lambda b: align(b, Profile(), vacancy)
    )
    assert len(added) == 1
    assert added[0]["text"].startswith("Validated checkout responses with Zod")
    assert Block("bullet", source) in result
    assert "Zod" in "\n".join(b.text for b in result).split("Technical Skills\n")[1]
