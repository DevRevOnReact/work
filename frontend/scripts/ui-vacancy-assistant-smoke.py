"""Region tabs and one-click per-question drafts; isolated API and clipboard fixtures."""
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3000"
    stamp = datetime.now(UTC).isoformat()
    resume_id = "00000000-0000-4000-8000-000000000001"
    records = [{"id": str(i) * 64, "vacancy_id": str(i) * 64, "resume_id": resume_id,
        "title": title, "company": "Fixture", "location": region, "regions": [region], "score": 85, "provider": "ashby",
        "canonical_url": f"https://jobs.ashbyhq.com/example/{i}", "published_at": stamp,
        "resume_filename": "Frontend.pdf", "search_name": "Frontend", "favorite": False, "eligibility": "eligible"}
        for i, (title, region) in enumerate([("Frontend Engineer USA", "USA"), ("Frontend Engineer Europe", "EUROPE"), ("Frontend Engineer Canada", "CANADA")], 1)]
    errors, checks = [], []
    output = Path(__file__).resolve().parents[2] / "data" / "ui-check"
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, width, mini in (("desktop", 1440, False), ("mobile", 390, False), ("telegram", 390, True)):
            drafts, posts, cv_posts = [], [], []
            steps, approvals = [], []
            preview = {}
            blocks = [{"kind": "heading", "text": "Experience"}, {"kind": "subheading", "text": "Fixture"},
                      {"kind": "bullet", "section": "Experience", "group": 1, "generate": True, "text": "Built React forms."}]
            new_case = "Validated fields before checkout."
            advice = {"index": 2, "action": "edit", "text": "Built React checkout forms."}
            headline = "Lead UI Engineer | Design Systems & Accessibility"
            anchor = {"id": "b"*24, "period": "2021 2024", "employer": "Fixture | Engineer",
                      "text": "Built typed React checkout forms with validation."}
            drafts.append({"id": "00000000-0000-4000-8000-000000000002", "question": "Earlier recruiter message", "instruction": "Earlier saved instruction",
                "mode": "reply", "vacancy": "", "language": "en", "resume_id": None, "status": "ready", "created_at": stamp,
                "result": {"variants": {"professional": "Earlier verified reply."}}})
            context = browser.new_context(viewport={"width": width, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
            if mini:
                context.add_init_script("window.Telegram={WebApp:{initData:'fixture-signature',ready(){},expand(){}}};")
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))

            def route_api(route):
                path = urlsplit(route.request.url).path
                query = parse_qs(urlsplit(route.request.url).query)
                method = route.request.method
                body = route.request.post_data_json if route.request.post_data else None
                if path == "/api/telegram-top" or path == "/api/backend/top-vacancies":
                    region = query.get("region", [""])[0]
                    items = [item for item in records if not region or region in item["regions"]]
                    value = {"items": items, "total": len(items), "all_count": len(records), "window_hours": 720, "min_score": 70,
                        "region_counts": {key: sum(key in item["regions"] for item in records) for key in ["EMEA", "EUROPE", "USA", "CANADA", "ASIA", "OTHER"]}}
                elif path in {"/api/backend/assistant/cv", "/api/telegram-assistant/cv"}:
                    assert body["vacancy_id"] == records[0]["vacancy_id"] and body["resume_id"] == resume_id
                    if mini:
                        assert route.request.headers["x-telegram-init-data"] == "fixture-signature"
                    assert body["all_resumes"]
                    cv_posts.append(body)
                    value = {"resume": {"id": resume_id, "filename": "Frontend.pdf", "reason": "Selected CV"},
                        "vacancy": {"title": records[0]["title"], "company": "Fixture"}, "filename": "Fixture-Frontend.pdf",
                        "document_sha256": "a" * 64, "preview_text": "Jane Doe\nReact TypeScript\nBuilt React components and forms.",
                        "warnings": ["Совпадение терминов не гарантирует прохождение ATS."],
                        "matched": [{"skill": "React", "term": "React (React.js)", "quote": "Built React components and forms.", "line": 3}],
                        "included": [{"skill": "React", "term": "React", "modality": "required", "alternatives": ["React"]},
                            {"skill": "Kubernetes", "term": "Kubernetes", "modality": "preferred", "alternatives": ["Kubernetes"]}]}
                    value["quality"] = {"pages": 1, "words": 450, "minimum": 9,
                        "criteria": [{"key": key, "label": label, "score": score, "details": "Проверено по тексту PDF."}
                            for key,label,score in [("vacancy_fit","Соответствие вакансии",9), ("ats","ATS-совместимость",10),
                                ("practice","Практическое применение технологий",9), ("technical","Техническая конкретика",9), ("english","Естественность английского",10),
                                ("persuasion","Убедительность для рекрутера и технического руководителя",9),
                                ("originality","Отсутствие шаблонных фраз и повторов",10),
                                ("structure","Читаемость и структура",10)]]}
                    if len(cv_posts) >= 2:
                        value["experience_edits"] = [{"source_id": "a" * 24, "employer": "Fixture | Engineer",
                            "text": "Built typed React checkout forms with validation."}]
                        value["preview_text"] = "Jane Doe\nExperience\nFixture | Engineer\nBuilt typed React checkout forms with validation.\nTechnical Skills\nReact TypeScript"
                        value["selection"] = {"omitted_count": 1, "words": 450,
                            "omitted": [{"section": "Experience", "context": "Earlier role", "text": "Maintained unrelated legacy scripts."}]}
                        value["concept_note"] = ""
                        if not approvals:
                            value["pipeline"] = {"id": "c"*64, "anchors": [anchor], "gaps": ["Docker"], "matrix": []}
                            value["pipeline"]["compare"] = name != "desktop"
                    else:
                        value["pipeline"] = {"id": "e"*64, "matrix": [], "technology": {
                            "issues": ["Работа над проектом завершилась до выхода React 19."],
                            "sources": [
                                {"name": "React 19 · useOptimistic", "release": "2024-12-05",
                                 "url": "https://react.dev/reference/react/useOptimistic",
                                 "guide": "Display a pending update before the server responds."},
                                {"name": "React 18", "release": "2022-03-29", "url": "javascript:alert(1)", "guide": ""},
                            ]}}
                        preview.update(value)
                elif path in {"/api/backend/assistant/chat", "/api/telegram-assistant/chat"}:
                    assert body == {"question": "Какие вакансии мне подходят?", "history": []}
                    if mini:
                        assert route.request.headers["x-telegram-init-data"] == "fixture-signature"
                    value = {"message": "Рекомендую Frontend Engineer.", "section": "top", "jobs": records[:1]}
                elif path.endswith("/cv/chat") and (body.get("review_indices") or body.get("review_edits")):
                    assert body["document_sha256"] == "f"*64
                    if body.get("review_indices"):
                        assert body["review_indices"] == [2]
                        value = {**preview, "document_sha256": "f"*64, "pipeline": {"id": "b"*64},
                                 "blocks": blocks, "chat": {"message": "Проверьте назначение формы.", "changes": [],
                                 "suggestions": [{**advice, "reason": "Уточните, для чего нужна форма."}]}}
                    else:
                        assert body["review_edits"] == [advice]
                        value = {**preview, "document_sha256": "2"*64, "pipeline": {"id": "3"*64},
                                 "blocks": [*blocks[:2], {**blocks[2], "text": advice["text"]}],
                                 "chat": {"message": "Правка сохранена.", "changes": [
                                     {"index": 2, "before": blocks[2]["text"], "after": advice["text"]}]}}
                elif path.endswith("/cv/blocks") or (path.endswith("/cv/chat") and body.get("block_edit")):
                    if mini:
                        assert route.request.headers["x-telegram-init-data"] == "fixture-signature"
                    moving = (body.get("block_edit") or {}).get("action") == "move"
                    if moving:
                        assert body["case_snapshot"] == "c"*64 and body["document_sha256"] == "d"*64
                    else:
                        assert body["case_snapshot"] == "b"*64 and body["document_sha256"] == "f"*64
                    if moving:
                        assert body["block_edit"]["indices"] == [3, 2]
                        value = {**preview, "document_sha256": "9"*64, "pipeline": {"id": "8"*64},
                                 "blocks": [*blocks[:2], {**blocks[2], "text": new_case}, blocks[2]],
                                 "chat": {"message": "Порядок пунктов изменён.", "changes": [
                                     {"before": blocks[2]["text"], "after": new_case}]}}
                    elif path.endswith("/cv/blocks"):
                        value = {"blocks": blocks}
                    elif body["block_edit"]["action"] == "delete":
                        assert body["block_edit"]["indices"] == [2]
                        value = {**preview, "document_sha256": "1"*64, "pipeline": {"id": "2"*64},
                                 "blocks": blocks[:2], "chat": {"message": "Пункт удалён.", "changes": [
                                     {"before": blocks[2]["text"], "after": ""}]}}
                    else:
                        edit = body["block_edit"]
                        assert edit["action"] in {"before", "after", "append"}
                        assert edit["indices"] == ([1] if edit["action"] == "append" else [2])
                        if edit.get("manual"):
                            assert body["instruction"] == new_case
                        position = 2 if edit["action"] == "before" else 3
                        value = {**preview, "document_sha256": "d"*64, "pipeline": {"id": "c"*64, "matrix": []},
                                 "blocks": [*blocks[:position], {**blocks[2], "text": new_case}, *blocks[position:]],
                                 "chat": {"message": "Проверьте кейс.", "changes": [
                                     {"index": position, "before": "", "after": new_case}]}}
                elif path.endswith("/cv/chat"):
                    if mini:
                        assert route.request.headers["x-telegram-init-data"] == "fixture-signature"
                    assert body["case_snapshot"] == "e"*64 and body["all_resumes"]
                    if body["instruction"] == "Заголовок: " + headline:
                        value = {**preview, "document_sha256": "d"*64, "pipeline": {"id": "a"*64, "matrix": []},
                                 "blocks": [{"kind": "role", "text": headline}, *blocks],
                                 "chat": {"message": "Проверьте заголовок.", "changes": [
                                     {"before": records[0]["title"], "after": headline, "topic": "Заголовок"}]}}
                    elif "Недостаточно раскрыто" in body["instruction"]:
                        assert len(body["instruction"]) > 1200
                        value = {**preview, "chat": {"message": "Подготовлены два примера.", "changes": [
                            {"before": "", "after": "Protected checkout against CSRF.", "topic": "Web Security", "employer": "Fixture"},
                            {"before": "", "after": "Tested checkout flows.", "topic": "Testing", "employer": "Fixture"}]}}
                    else:
                        assert body["instruction"] == "Сократи описание"
                        value = {**preview, "document_sha256": "f"*64, "pipeline": {"id": "b"*64, "matrix": []},
                                 "preview_text": "Built React forms.", "chat": {"message": "Сократил описание.",
                                 "changes": [{"before": "Built React components and forms.", "after": "Built React forms."}]}}
                elif path.endswith("/cv/synthesis"):
                    if mini:
                        assert route.request.headers["x-telegram-init-data"] == "fixture-signature"
                    assert body["run_id"] == "c"*64 and body["skill"] == "Docker"
                    if name != "desktop":
                        assert body["compare"] and 0 < body["budget"] <= 103
                    steps.append(body)
                    value = {"next": ["scenarios", "mapping", "writing", None][len(steps)-1],
                             "research": {"brief": "Use multi-stage builds.", "sources": [], "live": 0},
                             "proposals": [{"id": "d"*64, "match": {**anchor, "project": "Checkout"},
                                            "text": "Built multi-stage Docker images for the checkout frontend."}]}
                    if name != "desktop":
                        value.update(next=None, models=["gemma4:e4b-it-qat","ministral-3:8b"])
                        value["proposals"][0].update(model="ministral-3:8b",skill="Docker",covers=["Docker"])
                elif path.endswith("/cv/synthesis/confirm"):
                    assert body["confirmed"] and body["anchor"] == anchor["id"] and body["project"] == "Checkout"
                    assert body["proposal_id"] == "d"*64
                    assert bool(body.get("compare")) == (name != "desktop")
                    approvals.append(body)
                    value = {"count": 1}
                elif path in {"/api/backend/assistant/cv/file", "/api/telegram-assistant/cv/document"}:
                    assert body["document_sha256"] == ("a" if len(cv_posts) >= 2 else "f") * 64 and body["resume_id"] == resume_id
                    if len(cv_posts) == 1:
                        assert body["case_snapshot"] == "b"*64
                    if len(cv_posts) >= 2:
                        assert body["experience_edits"][0]["employer"] == "Fixture | Engineer"
                        assert "project_cases" not in body
                    if mini:
                        assert route.request.headers["x-telegram-init-data"] == "fixture-signature"
                        value = {"ok": True}
                    else:
                        route.fulfill(body=b"%PDF-fixture", content_type="application/pdf")
                        return
                elif path in {"/api/backend/assistant", "/api/telegram-assistant"}:
                    if method == "POST":
                        assert body["mode"] == "application" and body["vacancy_id"] == records[0]["vacancy_id"]
                        assert not body["vacancy"] and body["resume_id"] == resume_id
                        posts.append(body)
                        answer = {"kind": "application", "resume": {"id": resume_id, "filename": "Frontend.pdf", "reason": "Selected CV"},
                            "vacancy": {"title": records[0]["title"], "company": "Fixture", "location": "USA", "canonical_url": records[0]["canonical_url"],
                                "description": "Complete role description. " * 160 + "Important requirement near the end."},
                            "source": {"status": "visible_form", "source_url": records[0]["canonical_url"], "note": "Прочитаны видимые поля публичной формы."},
                            "facts": {"source.0": "Built React components and forms."}, "progress": {"done": 3, "total": 3},
                            "variants": {"professional": "Hello, I am interested in this role."}, "answers": [
                                {"id": "intro", "question": "Opening message", "source": "draft", "answer": "Hello, I am interested in this role.", "status": "ready", "type": "text", "required": False, "options": [], "evidence_ids": [], "note": ""},
                                {"id": "experience", "question": "Describe a React project", "source": "public_application_form", "answer": "I built React components and forms.", "status": "ready", "type": "textarea", "required": True, "options": [], "evidence_ids": ["source.0"], "note": "Ответ проверен по фактам."},
                                {"id": "salary", "question": "Salary expectations", "source": "public_application_form", "answer": "", "status": "needs_input", "type": "text", "required": True, "options": [], "evidence_ids": [], "note": "Подтвердите сумму и валюту."}]}
                        drafts.append({**body, "status": "ready", "created_at": stamp, "result": answer})
                        value = {"id": body["id"], "status": "queued"}
                    else:
                        selected = query.get("active", [drafts[-1]["id"] if drafts else ""])[0]
                        history = [d if d["id"] == selected or query.get("compact") != ["true"] else
                            {"id": d["id"], "mode": d["mode"], "question": d["question"][:180], "status": d["status"], "created_at": d["created_at"],
                             "summary": True, "result": {"vacancy": d["result"].get("vacancy", {})}} for d in reversed(drafts)]
                        if query.get("current_only") == ["true"]:
                            history = [d for d in drafts if d["id"] == selected]
                        value = {"drafts": history, "resumes": [{"id": resume_id, "filename": "Frontend.pdf", "variant": "frontend"}], "media_enabled": False, "notify_enabled": False}
                elif path == "/api/backend/resumes":
                    value = [{"id": resume_id, "filename": "Frontend.pdf", "variant": "frontend"}]
                elif path in {"/api/backend/searches", "/api/backend/automation/applications"}:
                    value = []
                elif path == "/api/backend/notifications/status":
                    value = {"telegram": False, "telegram_counts": {}, "last_error": None}
                elif path == "/api/backend/automation/settings":
                    value = {"enabled": False, "mode": "manual", "auto_apply": False, "browser_available": False}
                else:
                    errors.append("Unexpected request " + method + " " + path)
                    route.fulfill(status=500, json={"detail": "Unexpected fixture request"}); return
                route.fulfill(json=value)

            page.route("**/api/backend/**", route_api)
            page.route("**/api/telegram-top**", route_api)
            page.route("**/api/telegram-assistant**", route_api)
            page.route("https://telegram.org/**", lambda route: route.fulfill(body="", content_type="application/javascript"))
            page.goto(base + ("/telegram" if mini else "/top"))
            expect(page.get_by_role("group", name="Регион вакансий")).to_be_visible()
            page.get_by_role("button", name="USA", exact=False).click()
            expect(page.get_by_role("link", name="Frontend Engineer USA", exact=False)).to_be_visible()
            expect(page.get_by_role("link", name="Frontend Engineer Europe", exact=False)).to_have_count(0)
            page.get_by_role("button", name="Создать CV под вакансию", exact=True).click()
            page.get_by_text("Разбор CV", exact=True).click()
            page.get_by_text("Версии технологий и API · Замечаний: 1", exact=True).click()
            review = page.locator(".cv-review")
            expect(review.get_by_text("Работа над проектом завершилась до выхода React 19.")).to_be_visible()
            expect(review.get_by_text("React 19 · useOptimistic")).to_be_visible()
            expect(review.locator('time[datetime="2024-12-05"]')).to_have_text("05.12.2024")
            expect(review.get_by_text("Display a pending update before the server responds.")).to_be_visible()
            expect(review.locator("a")).to_have_count(1)
            expect(review.get_by_role("link")).to_have_attribute("href", "https://react.dev/reference/react/useOptimistic")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            expect(page.get_by_text("В CV включено терминов вакансии: 2.", exact=True)).to_be_visible()
            page.get_by_text("Редакционная оценка CV · 1 стр.", exact=True).click()
            expect(page.get_by_text("Соответствие вакансии: 9/10", exact=True)).to_be_visible()
            expect(page.get_by_text("ATS-совместимость: 10/10", exact=True)).to_be_visible()
            expect(page.locator(".cv-quality li")).to_have_count(8)
            expect(page.get_by_text("Отсутствие шаблонных фраз и повторов: 10/10", exact=True)).to_be_visible()
            page.get_by_text("Навыки под вакансию", exact=True).click()
            expect(page.get_by_text("Kubernetes", exact=True)).to_be_visible()
            expect(page.get_by_text("Не подтверждено в опыте", exact=False)).to_have_count(0)
            page.get_by_role("button", name="Открыть чат с Huihui").click()
            page.wait_for_url("**/telegram?view=chat&mode=cv" if mini else "**/chat?mode=cv")
            page.get_by_label("Сообщение для Huihui").fill(
                "| Навык | 9/10 |\n" * 90 + "Web Security Недостаточно раскрыто\nTesting Недостаточно раскрыто")
            page.get_by_role("button", name="Отправить", exact=True).click()
            expect(page.locator(".hui-diff")).to_have_count(2)
            expect(page.locator(".hui-answer").last).to_be_in_viewport(ratio=1)
            expect(page.locator(".hui-diff").first).to_contain_text("Новый пример · Fixture")
            expect(page.locator(".hui-diff").last).to_contain_text("Testing")
            page.get_by_role("button", name="Отклонить", exact=True).click()
            page.get_by_label("Сообщение для Huihui").fill("Заголовок: " + headline)
            page.get_by_role("button", name="Отправить", exact=True).click()
            expect(page.locator(".hui-diff")).to_contain_text(headline)
            expect(page.locator(".hui-doc")).not_to_contain_text(headline)
            page.get_by_role("button", name="Применить правки").click()
            expect(page.locator(".hui-doc")).to_contain_text(headline)
            page.reload()
            expect(page.locator(".hui-doc")).to_contain_text(headline)
            page.get_by_role("button", name="Отменить правку", exact=True).click()
            expect(page.locator(".hui-doc")).not_to_contain_text(headline)
            page.get_by_label("Сообщение для Huihui").fill("Сократи описание")
            page.get_by_role("button", name="Отправить", exact=True).click()
            page.get_by_role("button", name="Применить правки").click()
            page.reload()
            expect(page.get_by_role("log")).to_contain_text("Сократил описание.")
            page.get_by_text("Просмотреть текст CV", exact=True).click()
            expect(page.get_by_text("Built React forms.", exact=True)).to_be_visible()
            editor = page.get_by_role("dialog", name="Редактор резюме")
            editor.get_by_text("Включить редактор").click()
            editor.get_by_role("button", name="Built React forms.").click()
            editor.get_by_role("button", name="Что улучшить здесь?").click()
            expect(editor.get_by_label("Текст пункта")).to_have_value(advice["text"])
            expect(editor.locator(".cv-paragraph")).to_have_text(["Built React forms."])
            page.keyboard.press("Escape")
            card = page.get_by_role("region", name="Советы по резюме")
            expect(card).to_contain_text("Experience · Fixture · п. 1")
            card.get_by_label("Заменить").check()
            card.get_by_role("button", name="Применить выбранные · 1").click()
            expect(card).to_have_count(0)
            page.get_by_text("Открыть редактор CV", exact=True).click()
            expect(editor.locator(".cv-paragraph")).to_have_text([advice["text"]])
            editor.get_by_role("button", name="Отменить последнюю правку").click()
            editor.get_by_role("button", name="Built React forms.").click()
            editor.get_by_role("button", name="Удалить", exact=True).click()
            expect(editor.locator(".cv-paragraph")).to_have_count(0)
            expect(editor.get_by_role("button", name="Добавить пункт")).to_be_visible()
            editor.get_by_role("button", name="Отменить последнюю правку").click()
            expect(editor.locator(".cv-paragraph")).to_have_text(["Built React forms."])
            for action in ("append", "manual", "after", "before"):
                if action in ("append", "manual"):
                    editor.get_by_role("button", name="Добавить пункт").click()
                    expect(editor.locator(".cv-paragraph[aria-pressed=true]")).to_have_count(0)
                else:
                    editor.get_by_role("button", name="Built React forms.").click()
                    editor.get_by_role("button", name="Новый кейс").click()
                    if action == "before":
                        editor.get_by_role("button", name="До выделения").click()
                expected = ["Built React forms.", new_case]
                if action == "before":
                    expected.reverse()
                if action == "manual":
                    editor.get_by_role("button", name="Вручную").click()
                    editor.get_by_label("Текст пункта").fill(new_case)
                    editor.get_by_role("button", name="Добавить в CV").click()
                else:
                    editor.get_by_role("button", name="Создать кейс").click()
                    expect(editor.locator(".cv-paragraph")).to_have_text(expected)
                    editor.get_by_role("button", name="Применить", exact=True).click()
                expect(editor.locator(".cv-paragraph")).to_have_text(expected)
                if action == "append":
                    paragraphs = editor.locator(".cv-paragraph")
                    paragraphs.last.drag_to(paragraphs.first)
                    expect(paragraphs).to_have_text(expected[::-1])
                    editor.get_by_role("button", name="Отменить последнюю правку").click()
                    expect(paragraphs).to_have_text(expected)
                editor.get_by_role("button", name="Отменить последнюю правку").click()
                expect(editor.locator(".cv-paragraph")).to_have_text(["Built React forms."])
            assert editor.evaluate("d => d.scrollWidth <= d.clientWidth + 1")
            page.keyboard.press("Escape")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if mini:
                page.get_by_role("button", name="Получить CV в боте", exact=True).click()
                expect(page.get_by_text("CV отправлено вам в личный чат с ботом.", exact=True)).to_be_visible()
            else:
                with page.expect_download() as download_info:
                    page.get_by_role("button", name="Скачать CV (PDF)", exact=True).click()
                download = download_info.value
                assert download.suggested_filename == "Fixture-Frontend.pdf"
                assert Path(download.path()).read_bytes() == b"%PDF-fixture"
            page.go_back()
            page.get_by_role("button", name="USA", exact=False).click()
            page.get_by_role("link", name="Подготовить сообщение").first.click()
            expect(page.get_by_role("heading", name="Ответы по вопросам")).to_be_visible()
            page.get_by_text("Разбор CV", exact=True).click()
            expect(page.get_by_text("Версии технологий и API", exact=False)).to_have_count(0)
            expect(page.get_by_text("В CV включено терминов вакансии: 2.", exact=True)).to_be_visible()
            assert len(cv_posts) >= 2, "opening the assistant must generate a CV automatically"
            page.get_by_text("Просмотреть текст CV", exact=True).click()
            expect(page.get_by_text("Сокращения: 1 · Объём: 450 слов", exact=True)).to_be_visible()
            expect(page.locator(".vacancy-cv .description")).to_contain_text("Built typed React checkout forms with validation.")
            expect(page.get_by_text("Delivery approach", exact=True)).to_have_count(0)
            expect(page.get_by_text("Концепция проекта", exact=True)).to_have_count(0)
            if name == "desktop":
                page.get_by_text("Docker · 1 вариант", exact=True).click()
            else:
                expect(page.get_by_text("Docker · ministral-3:8b", exact=True)).to_be_visible()
            page.get_by_role("button", name="Проверить и дополнить").click()
            assert len(steps) == (4 if name == "desktop" else 1) and not approvals
            page.get_by_role("checkbox", name="Я выполнял эту работу", exact=False).check()
            page.get_by_role("button", name="Сохранить и пересобрать CV").click()
            expect(page.get_by_text("Сценарий сохранён", exact=False)).to_be_visible()
            assert len(approvals) == 1
            if mini:
                page.get_by_role("button", name="Получить CV в боте", exact=True).click()
                expect(page.get_by_text("CV отправлено вам в личный чат с ботом.", exact=True)).to_be_visible()
            else:
                with page.expect_download():
                    page.get_by_role("button", name="Скачать CV (PDF)", exact=True).click()
            assert len(posts) == 1, "one click must enqueue one durable draft"
            page.get_by_role("button", name="Скопировать ответ 1", exact=True).click()
            assert page.evaluate("navigator.clipboard.readText()") == "I built React components and forms."
            expect(page.get_by_role("button", name="Скопировать ответ 2", exact=True)).to_be_disabled()
            page.get_by_label("Ответ на вопрос 2", exact=True).fill("USD 90000 per year")
            page.get_by_role("button", name="Скопировать ответ 2", exact=True).click()
            assert page.evaluate("navigator.clipboard.readText()") == "USD 90000 per year"
            page.get_by_role("button", name="Скопировать все ответы", exact=True).click()
            assert "Describe a React project" in page.evaluate("navigator.clipboard.readText()")
            assert "USD 90000 per year" in page.evaluate("navigator.clipboard.readText()")
            page.get_by_text("Описание вакансии, использованное для ответов", exact=True).click()
            expect(page.get_by_text("Important requirement near the end.", exact=False)).to_be_visible()
            page.get_by_text("Описание вакансии, использованное для ответов", exact=True).click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name + " overflow"
            page.screenshot(path=str(output / f"vacancy-answers-{name}.png"), full_page=True)
            expect(page.get_by_role("heading", name="История за 7 дней", exact=True)).to_have_count(0)
            expect(page.get_by_role("button", name="Earlier recruiter message", exact=False)).to_have_count(0)
            page.reload()
            expect(page.get_by_role("heading", name="Ответы по вопросам")).to_be_visible()
            assert len(posts) == 1, "reload must restore history without generating again"
            page.get_by_role("button", name="Обновить ответы", exact=True).click()
            expect(page.get_by_text("Ответы готовятся заново", exact=False)).to_be_visible()
            expect(page.get_by_role("heading", name="Ответы по вопросам")).to_be_visible()
            assert len(posts) == 2 and posts[-1]["id"] != posts[0]["id"], "explicit retry must create one fresh preparation"
            assert not posts[-1]["notify"] and posts[-1]["question"] == posts[0]["question"]
            page.reload()
            expect(page.get_by_role("heading", name="Ответы по вопросам")).to_be_visible()
            assert len(posts) == 2, "reloading a retried packet must not duplicate generation"
            page.goto(base + ("/telegram?view=chat" if mini else "/chat"))
            page.get_by_role("button", name="Какие вакансии мне подходят?").click()
            page.get_by_label("Сообщение для Huihui").press("Enter")
            expect(page.get_by_role("log")).to_contain_text("Рекомендую Frontend Engineer.")
            expect(page.get_by_role("button", name="Создать CV под вакансию")).to_be_visible()
            if width < 800:
                page.get_by_role("button", name="Чаты", exact=True).click()
            page.locator(".hui aside").get_by_role("button", name="Frontend Engineer USA").click()
            expect(page.get_by_role("log")).to_contain_text("Сократил описание.")
            page.locator(".hui-top").get_by_role("button", name="Общий чат").click()
            expect(page.get_by_role("log")).to_contain_text("Рекомендую Frontend Engineer.")
            checks.append(name)
            context.close()
        browser.close()
    assert not errors, errors
    print(json.dumps({"regions": True, "one_click": True, "per_question_copy": True, "copy_all": True, "manual_unknowns": True,
        "reload_without_regeneration": True, "explicit_regeneration": True, "vacancy_cv": True, "cv_download": True,
        "layouts": checks, "external_actions": 0, "browser_errors": errors}))


if __name__ == "__main__":
    main()
