import hashlib
import json

import httpx
import pytest
from test_tailoring import add_resume
from test_vacancy_cv import cv_setup  # noqa: F401

from jobpilot.config import settings

NEW = "Added PostgreSQL transactions to Python order APIs so a failed payment rolls back the pending order."


@pytest.fixture
def editor(db, request, tmp_path, monkeypatch):
    client, _, _, job = request.getfixturevalue("cv_setup")
    cv = add_resume(
        db,
        tmp_path,
        """Alex Doe
Backend Engineer
Summary
Backend engineer building order APIs.
Experience
Shop | Developer
Jan 2022 - Present
• Built Python order APIs using PostgreSQL for customer orders.
• Configured Docker builds for the checkout service.
Acme | Engineer
Jan 2017 - Dec 2020
• Automated monthly finance exports with Python.
Skills
Python, Docker, PostgreSQL
Education
University 2015""",
        "shop.txt",
        monkeypatch,
    )
    db.commit()
    src = dict(vacancy_url=job.canonical_url, resume_id=cv.id, all_resumes=True)
    response = client.post("/assistant/cv", json={**src, "base_only": True})
    assert response.status_code == 200, response.text
    report = response.json()
    rows = report["blocks"]
    index = next(i for i, b in enumerate(rows) if b["text"].startswith("Built Python"))
    assert rows[index]["section"] == "Experience"
    return client, dict(**src, huihui_only=True), report, index


def snapshot(src, report):
    return {**src, "case_snapshot": report["pipeline"]["id"], "document_sha256": report["document_sha256"]}


def edit(client, src, report, indices, action="edit", text="Сократи"):
    return client.post(
        "/assistant/cv/chat",
        json={
            **snapshot(src, report),
            "instruction": text,
            "block_edit": {"indices": indices, "action": action},
        },
    )


def mock_model(monkeypatch, changes):
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    calls = []

    def post(url, **kwargs):
        payload = kwargs["json"]
        calls.append(json.loads(payload["messages"][1]["content"]))
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"message": {"content": json.dumps({"message": "Готово", "changes": changes})}},
        )

    monkeypatch.setattr(httpx, "post", post)
    return calls


def test_manual_and_undo(editor):
    client, src, report, i = editor
    response = edit(client, src, report, [i], text=NEW)
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["blocks"] == [
        *report["blocks"][:i],
        {**report["blocks"][i], "text": NEW},
        *report["blocks"][i + 1 :],
    ]
    assert updated["document_sha256"] != report["document_sha256"]
    for version in [updated, report]:
        restore = client.post("/assistant/cv/blocks", json=snapshot(src, version))
        assert restore.status_code == 200
        assert restore.json()["blocks"] == version["blocks"]
        pdf = client.post("/assistant/cv/file", json=snapshot(src, version))
        assert pdf.status_code == 200
        assert hashlib.sha256(pdf.content).hexdigest() == version["document_sha256"]
    stale = {**report, "document_sha256": updated["document_sha256"]}
    assert edit(client, src, stale, [i]).status_code == 409


@pytest.mark.parametrize("action", ["before", "after"])
def test_insert_at_anchor(editor, monkeypatch, action):
    client, src, report, i = editor
    calls = mock_model(monkeypatch, [{"index": i, "text": NEW}])
    response = edit(client, src, report, [i], action, "Добавь кейс про транзакции PostgreSQL")
    assert response.status_code == 200, response.text
    assert list(calls[0]["lines"]) == [str(i)]
    assert calls[0]["vacancy_tasks"] and "finance exports" not in str(calls[0])
    proposed = response.json()
    at = i + int(action == "after")
    assert proposed["chat"]["changes"][0]["index"] == at
    rows = proposed["blocks"]
    assert rows[at]["text"] == NEW
    original = [(b["kind"], b["text"]) for b in report["blocks"]]
    assert [(b["kind"], b["text"]) for b in rows[:at] + rows[at + 1 :]] == original
    assert edit(client, src, proposed, [at], text=NEW.replace("pending", "open")).status_code == 200
    pdf = client.post("/assistant/cv/file", json=snapshot(src, proposed))
    assert hashlib.sha256(pdf.content).hexdigest() == proposed["document_sha256"]
    assert len(calls) == 1


def test_guard_selection_and_invalid_model(editor, monkeypatch):
    client, src, report, i = editor
    rows = report["blocks"]
    other = next(j for j, b in enumerate(rows) if "finance exports" in b["text"])
    changes = [{"index": other, "text": NEW}]
    calls = mock_model(monkeypatch, changes)
    for indices in [[i, i], [i, other], [-1], [len(rows)], [0], [rows[i]["group"]]]:
        assert edit(client, src, report, indices, "rewrite").status_code == 422
    assert not calls
    assert edit(client, src, report, [i], "rewrite").status_code == 422
    changes[0] = {"index": i, "text": NEW + " Revenue increased by 80%."}
    assert edit(client, src, report, [i], "after").status_code == 422
    changes[:] = [
        {"index": j, "text": rows[j]["text"].replace("Built", "Developed").replace("Configured", "Created")}
        for j in (i, i + 1)
    ]
    response = edit(client, src, report, [i + 1, i], "rewrite")
    assert response.status_code == 200, response.text
    assert len(response.json()["chat"]["changes"]) == 2
