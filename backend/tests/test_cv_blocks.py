import hashlib
import json

import httpx
import pytest
from test_tailoring import add_resume
from test_vacancy_cv import cv_setup  # noqa: F401

from jobpilot import cv_advice
from jobpilot.config import settings
from jobpilot.cv_pdf import Block
from jobpilot.domain import JobInput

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
    src = {"vacancy_url": job.canonical_url, "resume_id": cv.id, "all_resumes": True}
    response = client.post("/assistant/cv", json={**src, "base_only": True})
    assert response.status_code == 200, response.text
    report = response.json()
    rows = report["blocks"]
    index = next(i for i, b in enumerate(rows) if b["text"].startswith("Built Python"))
    assert rows[index]["section"] == "Experience"
    return client, dict(**src, huihui_only=True), report, index


def snapshot(src, report):
    return {**src, "case_snapshot": report["pipeline"]["id"], "document_sha256": report["document_sha256"]}


def edit(client, src, report, indices, action="edit", text="Сократи", manual=False):
    return client.post(
        "/assistant/cv/chat",
        json={
            **snapshot(src, report),
            "instruction": text,
            "block_edit": {"indices": indices, "action": action, "manual": manual},
        },
    )


def mock_model(monkeypatch, changes, first_empty=False):
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    calls = []

    def post(url, **kwargs):
        payload = kwargs["json"]
        calls.append(json.loads(payload["messages"][1]["content"]))
        answer = {"message": "Готово", "changes": changes}
        if payload["format"]["required"] == ["text"]:
            assert list(payload["format"]["properties"]) == ["text"]
            answer = {"text": "" if first_empty and len(calls) == 1 else changes[0]["text"]}
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"message": {"content": json.dumps(answer)}},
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
    assert calls[0]["selected"] == [report["blocks"][i]["text"]]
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


def test_generate_at_end_of_company_without_selection(editor, monkeypatch):
    client, src, report, i = editor
    rows = report["blocks"]
    company = rows[i]["group"]
    calls = mock_model(monkeypatch, [{"text": NEW}], first_empty=True)
    response = edit(client, src, report, [company], "append", "Раскрой транзакции в PostgreSQL")
    assert response.status_code == 200, response.text
    assert len(calls) == 2 and calls[1]["repair"]
    assert not calls[0]["selected"]
    assert rows[i]["text"] in calls[0]["work"] and rows[i + 1]["text"] in calls[0]["work"]
    assert "finance exports" not in str(calls)
    new = response.json()
    assert new["blocks"][i + 2]["text"] == NEW
    assert new["blocks"][i + 2]["group"] == company
    assert new["blocks"][i + 3]["text"] == "Acme | Engineer"
    pdf = client.post("/assistant/cv/file", json=snapshot(src, new))
    assert hashlib.sha256(pdf.content).hexdigest() == new["document_sha256"]
    assert len(calls) == 2


def test_manual_append_and_adjacent_insert_when_model_offline(editor):
    client, src, report, i = editor
    rows = report["blocks"]
    for action, target, at in [("append", rows[i]["group"], i + 2), ("after", i, i + 1), ("before", i, i)]:
        response = edit(client, src, report, [target], action, NEW, manual=True)
        assert response.status_code == 200, response.text
        new = response.json()
        assert new["blocks"][at]["text"] == NEW
        assert new["chat"]["changes"][0]["index"] == at
        assert new["blocks"][at]["group"] == rows[i]["group"]
        assert client.post("/assistant/cv/file", json=snapshot(src, new)).status_code == 200
    for j in [
        0,
        i,
        next(j for j, b in enumerate(rows) if b["text"] == "Experience"),
        next(j for j, b in enumerate(rows) if b["text"] == "Education"),
    ]:
        assert edit(client, src, report, [j], "append", NEW, manual=True).status_code == 422
    assert edit(client, src, report, [i], "after", NEW).status_code == 503


def test_append_to_empty_company():
    from test_tailoring import job

    from jobpilot.cv_blocks import BlockEdit, edit_blocks
    from jobpilot.cv_pdf import Block

    rows = [
        Block("heading", "Experience"),
        Block("subheading", "Shop | Developer"),
        Block("meta", "2020 - 2024"),
        Block("subheading", "Acme | Developer"),
    ]
    blocks, chat = edit_blocks(
        rows, BlockEdit(action="append", indices=[1], manual=True), NEW, job("Python"), {}
    )
    assert blocks == [*rows[:3], Block("bullet", NEW), rows[3]]
    assert chat["changes"][0]["index"] == 3


def test_editor_keeps_all_bullets_when_whole_roles_overflow():
    from io import BytesIO

    from pypdf import PdfReader

    from jobpilot.cv_pdf import Block, render_edited_pdf, render_pdf

    rows = [Block("heading", "Experience")]
    for role in range(3):
        rows.extend([Block("subheading", f"Company {role} | Developer"), Block("meta", "2015 - 2019")])
        rows.extend(Block("bullet", f"Paragraph {role}-{i}.") for i in range(35))
    assert len(PdfReader(BytesIO(render_pdf(rows, compact=True))).pages) == 3
    fitted = render_edited_pdf(rows)
    pdf = PdfReader(BytesIO(fitted))
    assert len(pdf.pages) == 2
    text = " ".join(page.extract_text() for page in pdf.pages)
    assert all(b.text in text for b in rows)
    assert fitted == render_edited_pdf(rows)


def test_first_case_from_project_description(monkeypatch):
    from test_tailoring import job

    from jobpilot.cv_blocks import BlockEdit, edit_blocks
    from jobpilot.cv_pdf import Block

    rows = [
        Block("heading", "Experience"),
        Block("subheading", "Shop | Developer"),
        Block("meta", "2020 - 2024"),
        Block("heading", "Education"),
    ]
    calls = mock_model(monkeypatch, [{"text": NEW}])
    blocks, _ = edit_blocks(
        rows,
        BlockEdit(action="append", indices=[1]),
        "Транзакции PostgreSQL для отката заказов при ошибке платежа",
        job("Python"),
        {"requirements": {}, "evidence": []},
    )
    assert blocks == [*rows[:3], Block("bullet", NEW), rows[3]]
    assert calls[0]["period"] == "2020 - 2024"


def test_crm_case_after_reporting_before_next_bullet(monkeypatch):
    from test_tailoring import job

    from jobpilot.cv_blocks import BlockEdit, edit_blocks
    from jobpilot.cv_pdf import Block

    rows = [
        Block("heading", "Experience"),
        Block("subheading", "CRM | Senior Software Engineer"),
        Block("meta", "Feb 2024 - Aug 2025"),
        Block(
            "bullet",
            "Developed CRM reporting APIs with Python, Flask, SQLAlchemy, and PostgreSQL. Tuned slow queries and cached frequent reads.",
        ),
        Block(
            "bullet",
            "Implemented internal REST APIs with Flask, SQLAlchemy and PostgreSQL for CRM operations.",
        ),
        Block("subheading", "Next | Engineer"),
    ]
    proposal = "Added cursor pagination to CRM reports with SQLAlchemy so exports could resume from the last processed order."
    calls = mock_model(monkeypatch, [{"text": proposal}])
    blocks, _ = edit_blocks(
        rows,
        BlockEdit(action="after", indices=[3]),
        "Пагинация для отчётов",
        job("Flask and SQLAlchemy"),
        {"requirements": {}, "evidence": []},
    )
    assert blocks == [*rows[:4], Block("bullet", proposal), *rows[4:]]
    assert calls[0]["selected"] == [rows[3].text] and calls[0]["work"] == [rows[4].text]


def test_delete_selected_only_and_replay_pdf(editor):
    client, src, report, index = editor
    rows = report["blocks"]
    group = rows[index]["group"]
    indices = [i for i, row in enumerate(rows) if row.get("group") == group]
    assert len(indices) >= 2
    other = next(i for i, row in enumerate(rows) if row.get("section") == "Experience" and i not in indices)
    for invalid in ([group], [index, other], [index, index]):
        assert edit(client, src, report, invalid, "delete").status_code == 422
    for chosen in ([index], indices):
        response = edit(client, src, report, chosen, "delete")
        assert response.status_code == 200, response.text
        revised = response.json()
        assert revised["preview_text"] == "\n".join(row["text"] for i, row in enumerate(rows) if i not in chosen)
        for version in (revised, report):
            pdf = client.post("/assistant/cv/file", json=snapshot(src, version))
            assert hashlib.sha256(pdf.content).hexdigest() == version["document_sha256"]


def test_move_within_role_and_download(editor):
    client, src, report, index = editor
    report = edit(client, src, report, [index], "before", NEW, manual=True).json()
    rows = report["blocks"]
    other = next(i for i, row in enumerate(rows) if row.get("section") == "Experience" and row["group"] != rows[index]["group"])
    for invalid in ([index], [index, index], [index, other], [rows[index]["group"], index]):
        assert edit(client, src, report, invalid, "move").status_code == 422
    for start, end in ((index, index + 2), (index + 2, index)):
        result = edit(client, src, report, [start, end], "move")
        assert result.status_code == 200, result.text
        revised = result.json()
        expected = [b["text"] for b in rows]
        expected.insert(end, expected.pop(start))
        assert revised["preview_text"] == "\n".join(expected)
        pdf = client.post("/assistant/cv/file", json=snapshot(src, revised))
        assert hashlib.sha256(pdf.content).hexdigest() == revised["document_sha256"]


def test_review_is_read_only_and_scoped_then_applies_only_selected(editor, monkeypatch):
    client, src, original, i = editor
    text = "Developed Python APIs for customer orders using PostgreSQL."
    reason = "Поставьте назначение API до названия базы данных, чтобы было понятно, с чем работал сервис."
    calls = mock_model(monkeypatch, [
        {"index": i, "text": text, "reason": reason},
        {"index": i + 1, "text": "Configured Docker builds for checkout in 2020.", "reason": reason},
        {"index": 0, "text": "Changed the name", "reason": reason},
    ])
    path = "/assistant/cv/chat"
    response = client.post(path, json={**snapshot(src, original), "instruction": "Как усилить описание опыта?"})
    assert response.status_code == 200, response.text
    assert calls[0]["vacancy_tasks"] and all(row["section"] == "Experience" for row in calls[0]["lines"].values())
    result = response.json()
    assert result["document_sha256"] == original["document_sha256"]
    assert result["blocks"] == original["blocks"] and not result["chat"]["changes"]
    suggestions = result["chat"]["suggestions"]
    assert [s["text"] for s in suggestions if s["text"]] == [text]
    assert suggestions[0]["reason"] == reason and suggestions[0]["index"] == i
    assert "Python" in suggestions[0]["requirement"]
    # The scoped request cannot target a different paragraph or expose an unrelated company.
    limited = client.post(path, json={**snapshot(src, result), "instruction": "Советы", "review_indices": [i + 1]})
    assert list(calls[-1]["lines"]) == [str(i + 1)]
    assert {s["index"] for s in limited.json()["chat"]["suggestions"]} == {i + 1}
    assert client.post(path, json={**snapshot(src, result), "instruction": "Советы", "review_indices": [0]}).status_code == 422
    chosen = {k: suggestions[0][k] for k in ("index", "action", "text")}
    response = client.post(path, json={**snapshot(src, result), "instruction": "Применить", "review_edits": [chosen]})
    updated = response.json()
    assert updated["blocks"][i]["text"] == text
    assert updated["blocks"][i+1:] == original["blocks"][i+1:]
    assert len(calls) == 2


def test_review_insert_and_replace_are_atomic_and_replay_in_pdf(editor):
    client, src, original, i = editor
    path = "/assistant/cv/chat"
    insert = {"index": i, "action": "after", "text": NEW}
    replacement = {"index": i + 1, "action": "edit", "text": "Configured Docker builds for checkout."}
    body = {**snapshot(src, original), "instruction": "Применить"}
    for invalid in [insert, {**replacement, "index": 0}, {**replacement, "text": NEW}]:
        assert client.post(path, json={**body, "review_edits": [insert, invalid]}).status_code == 422
    response = client.post(path, json={**body, "review_edits": [insert, replacement]})
    assert response.status_code == 200, response.text
    updated = response.json()
    rows = updated["blocks"]
    assert [row["text"] for row in rows[i+1:i+3]] == [NEW, replacement["text"]]
    assert [c["index"] for c in updated["chat"]["changes"]] == [i + 1, i + 2]
    assert next(b for b in rows if "finance exports" in b["text"])["group"] == i + 3
    incorrect = {**body, "case_snapshot": updated["pipeline"]["id"], "review_edits": [insert]}
    assert client.post(path, json=incorrect).status_code == 409
    for report in (original, updated):
        pdf = client.post("/assistant/cv/file", json=snapshot(src, report))
        assert hashlib.sha256(pdf.content).hexdigest() == report["document_sha256"]


def test_review_offline_gives_actionable_hint_for_exact_line(editor, monkeypatch):
    client, src, original, i = editor
    monkeypatch.setattr(settings(), "assistant_model_url", "")
    response = client.post("/assistant/cv/chat", json={
        **snapshot(src, original), "instruction": "Что улучшить?", "review_indices": [i]})
    assert response.status_code == 200
    tip, = response.json()["chat"]["suggestions"]
    assert tip["index"] == i and "API" in tip["reason"]
    assert response.json()["document_sha256"] == original["document_sha256"]


def test_review_separates_advice_from_edits_and_history():
    for advice in ("Что можно сделать лучше?", "Как усилить описание опыта?", "Где добавить кейс?",
                   "Можешь подсказать, что изменить?", "How can I improve my CV?", "Review my summary"):
        assert cv_advice.requested(advice)
    for edit_request in ("Что изменилось?", "Улучши описание опыта", "Не меняй текст",
                         "Что исправить\nЗаголовок: Backend Engineer\nОсновной акцент: Python", "Add a case"):
        assert not cv_advice.requested(edit_request)


def test_review_suggests_source_case_only_for_matching_period_or_asks_for_details(monkeypatch):
    monkeypatch.setattr(settings(), "assistant_model_url", "")
    job = JobInput(title="Backend Engineer", provider="manual", external_id="x", canonical_url="",
                   company="Test", location="", description="Requirements: Experience with Kafka and Python for processing order events.")
    blocks = [Block("heading", "Experience"), Block("subheading", "Shop | Engineer"),
              Block("meta", "Jan 2022 - Present"), Block("bullet", "Built Python services for processing order events.")]
    fact = {"employer": "Shop | Engineer", "period": "01/2022 present",
            "text": "Cut PostgreSQL query latency by 40% by indexing order timestamps for Python reports."}
    trace = {"evidence": [fact], "requirements": {}}
    restored, = cv_advice.review(blocks, "Что добавить в проекты?", job, [], trace)["suggestions"]
    assert restored["action"] == "after" and restored["text"] == fact["text"] and restored["index"] == 3
    fact["period"] = "01/2019 01/2020"
    suggestion, = cv_advice.review(blocks, "Что добавить в проекты?", job, [], trace)["suggestions"]
    assert suggestion["action"] == "after" and suggestion["text"] == "" and "Kafka" in suggestion["requirement"]
    assert suggestion["index"] == 3 and "Если применяли" in suggestion["reason"]


def test_review_keeps_question_when_model_needs_more_facts(editor, monkeypatch):
    client, src, original, i = editor
    reason = "Как обрабатывали повторный запрос после сбоя API?"
    mock_model(monkeypatch, [{"index": i, "text": "", "reason": reason}])
    result = client.post("/assistant/cv/chat", json={**snapshot(src, original), "instruction": "Как усилить опыт?",
                                                     "review_indices": [i]}).json()
    tip, = result["chat"]["suggestions"]
    assert tip["reason"] == reason and tip["text"] == "" and not result["chat"]["changes"]
    assert result["blocks"] == original["blocks"]
