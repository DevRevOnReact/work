"""Evidence, archive, settings and outcomes in isolated desktop/mobile browser fixtures."""
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3000"
    stamp = datetime.now(UTC).isoformat()
    keys = ["availability", "role", "stack", "responsibilities", "experience", "domain", "ownership", "production", "communication", "other"]
    explanation = {"score_min": 78, "score_max": 88, "category": "clarify", "category_reason": "Не подтверждено оформление из Грузии",
        "scoring_version": "matching-v3.0", "direction": "frontend", "active_resume_id": "resume", "resume_filename": "Frontend.pdf",
        "evaluated_criteria": 9, "description_quality": {"level": "full"}, "uncertainties": ["Возможность B2B из Грузии"],
        "top_matches": [{"match": "React", "resume": {"quote": "Built React forms.", "source": "Frontend.pdf", "line": 12}}],
        "criteria": [{"key": key, "label": key, "score_min": 0 if i == 0 else 8 if i < 4 else 9,
            "score_max": 10 if i == 0 else 8 if i < 4 else 9, "reason": "Evidence retained", "max_score": 10} for i, key in enumerate(keys)],
        "constraints": [{"category": "engagement", "status": "unknown", "quote": "Remote Europe", "reason": "Country list not provided"}]}
    job = {"provider": "ashby", "external_id": "example:1", "canonical_url": "https://jobs.ashbyhq.com/example/1", "title": "Frontend Engineer",
        "company": "Fixture Company", "description": "React forms and API integration.", "location": "Remote Europe", "published_at": stamp,
        "discovered_at": stamp, "verified_at": stamp, "verification_status": "source_feed_confirmed", "score": 78, "score_min": 78,
        "score_max": 88, "category": "clarify", "pool": "active", "eligibility": "unknown", "explanation": explanation,
        "vacancy_id": "vacancy", "search_id": "search", "resume_id": "resume"}
    search = {"id": "search", "name": "Frontend search", "resume_id": "resume", "enabled": True, "status": "complete", "completed_at": stamp,
        "filters": {"direction": "frontend"}, "results": [job], "errors": [], "result_count": 1,
        "progress": {"stage": "complete", "message": "Поиск завершён частично", "complete": False, "scoring_version": "matching-v3.0",
            "unique_vacancies": 1, "duplicates": 0, "selection": {"clarify": 1, "unknown_conditions": 1},
            "source_diagnostics": {"source": {"provider": "ashby", "company": "Fixture Company", "complete": False, "pages": 2,
                "stops": [{"reason": "page_budget"}]}}}}
    policy = {"initial_days": 30, "repeat_days": 7, "source_page_budget": 30, "per_query_pages": 5, "source_request_budget": 36,
        "adjacent_backend_enabled": False, "geography": ["", "georgia"], "queries": {"frontend": ["frontend", "React TypeScript"],
            "fullstack": ["full stack"], "applied_ai": ["LLM engineer"], "backend": ["Python backend"]}}
    actions, errors = [], []

    def route_api(route):
        path = urlsplit(route.request.url).path.split("/api/backend/", 1)[1]
        method = route.request.method
        body = route.request.post_data_json if route.request.post_data else None
        if path == "searches":
            value = [search]
        elif path == "resumes":
            value = [{"id": "resume", "filename": "Frontend.pdf", "variant": "frontend", "active": True}]
        elif path == "vacancies/imported":
            value = []
        elif path == "vacancies/import":
            assert method == "POST" and body["url"] == job["canonical_url"]
            value = {**job, "vacancy_id": "a" * 64}
        elif path == "assistant" and method == "POST":
            assert body["resume_id"] == "resume" and body["vacancy_id"] == "a"*64
            assert body["vacancy_url"] == job["canonical_url"] and body["mode"] == "application"
            assert body["question"] == "Why React?" and not body["notify"]
            value = {"id": body["id"], "status": "queued"}
        elif path == "assistant":
            draft = parse_qs(urlsplit(route.request.url).query)["active"][0]
            cards = [{"id": str(i), "question": question, "source": source, "status": "ready",
                      "answer": answer, "options": [], "evidence_ids": []}
                     for i, (question, source, answer) in enumerate([
                        ("Opening message", "draft", "Hello team!"), ("Why React?", "owner_added", "Reusable components.")])]
            value = {"drafts": [{"id": draft, "status": "ready", "result": {"answers": cards}}]}
        elif path == "assistant/cv":
            assert body["vacancy_id"] == "a" * 64 and body["resume_id"] == "resume"
            assert body["vacancy_url"] == job["canonical_url"] and body["huihui_only"]
            value = {"vacancy": job, "resume": {"id": "resume", "filename": "Frontend.pdf"},
                     "filename": "tailored.pdf", "preview_text": "Frontend CV", "document_sha256": "b" * 64,
                     "matched": [], "warnings": []}
        elif path == "searches/run-all":
            assert method == "POST"
            actions.append(("run-all", body))
            value = {"queued": 1, "busy": 0, "failed": 0, "created": 0, "covered": 1, "total": 1, "skipped": []}
        elif path == "searches/combined":
            review = parse_qs(urlsplit(route.request.url).query).get("review", ["true"]) == ["true"]
            value = {"matched": 0, "review": 1, "showing_review": review, "total": int(review),
                     "items": [{**job, "review_reason": "unconfirmed_tasks"}] if review else []}
        elif path == "searches/search":
            value = search
        elif path == "search-policy":
            if method == "PUT":
                actions.append(("policy", body))
                policy.update(body)
            value = policy
        elif path == "searches/search/assessments":
            query = parse_qs(urlsplit(route.request.url).query)
            value = {"total": 1, "items": [{**job, "category": query.get("category", ["clarify"])[0], "pool": "unknown_date", "published_at": None}]}
        elif path == "searches/search/reevaluate":
            actions.append(("reevaluate", body)); value = {"evaluated": 1}
        elif path == "recruitment-outcomes":
            actions.append(("outcome", body)); value = {"id": "outcome"}
        elif path == "vacancy-records/vacancy/history":
            value = [{"id": 1, "created_at": stamp, "detail": {"changes": {"salary": {"before": None, "after": "USD 100000/year"}}}}]
        elif path == "automation/settings":
            value = {"enabled": False, "mode": "manual", "auto_apply": False, "browser_available": False, "authorized_domains": []}
        elif path == "automation/applications":
            value = []
        else:
            errors.append("Unexpected API: " + method + " " + path)
            route.fulfill(status=500, json={"detail": "Unexpected fixture request"}); return
        route.fulfill(json=value)

    output = Path(__file__).resolve().parents[2] / "data" / "ui-check"
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, width in (("desktop", 1440), ("mobile", 390)):
            page = browser.new_page(viewport={"width": width, "height": 900})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/api/backend/**", route_api)
            page.goto(base + "/")
            expect(page.get_by_role("heading", name="Frontend search")).to_be_visible()
            page.get_by_role("button", name="Вакансия по ссылке").click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_label("Ссылка на вакансию").fill(job["canonical_url"])
            dialog.get_by_role("button", name="Добавить", exact=True).click()
            expect(dialog.get_by_role("link", name=job["title"])).to_have_attribute("href", job["canonical_url"])
            expect(dialog.get_by_label("Исходное резюме")).to_have_value("resume")
            expect(dialog.get_by_role("link", name="Перейти к отклику")).to_have_attribute("href", job["canonical_url"])
            page.once("dialog", lambda prompt: prompt.accept())
            with page.expect_request("**/vacancies/import") as refreshed:
                dialog.get_by_role("button", name="Обновить по ссылке").click()
            assert refreshed.value.post_data_json["refresh"] is True
            expect(dialog.get_by_role("button", name="Обновить по ссылке")).to_be_enabled()
            dialog.get_by_role("button", name="Создать CV под вакансию").click()
            expect(dialog.get_by_role("button", name="Скачать CV (PDF)")).to_be_visible()
            dialog.get_by_text("Сообщение рекрутеру и ответы на вопросы", exact=True).click()
            dialog.get_by_label("Дополнительные вопросы").fill("Why React?")
            dialog.get_by_role("button", name="Подготовить сообщение и ответы").click()
            expect(dialog.get_by_label("Ответ на первое сообщение")).to_have_value("Hello team!")
            expect(dialog.get_by_label("Ответ на вопрос 1")).to_have_value("Reusable components.")
            assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
            dialog.get_by_label("Исходное резюме").select_option("")
            expect(dialog.get_by_label("Ответ на вопрос 1")).to_have_count(0)
            assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth"), name + " dialog overflow"
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()
            page.get_by_role("button", name="Искать по всем резюме", exact=True).click()
            expect(page.get_by_role("heading", name="Вакансии по всем резюме")).to_be_visible()
            expect(page.locator(".search-result > summary")).to_contain_text("В резюме не найден пример")
            page.get_by_role("button", name="Подходящие · 0").click()
            expect(page.get_by_text("Подтверждённых совпадений пока нет", exact=False)).to_be_visible()
            page.get_by_role("button", name="Проверить вручную · 1").click()
            expect(page.locator(".search-result > summary")).to_contain_text("Frontend.pdf")
            expect(page.get_by_text("Автоотклик здесь отключён", exact=False)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name + " combined overflow"
            page.get_by_role("button", name="Frontend search", exact=True).click()
            expect(page.get_by_role("heading", name="Frontend search")).to_be_visible()
            page.locator(".search-result > summary").first.click()
            expect(page.get_by_text("78–88", exact=False)).to_be_visible()
            page.get_by_text("Разбор оценки ·", exact=False).click()
            expect(page.locator(".criteria-list .criterion")).to_have_count(10)
            page.get_by_text("Условия допуска и исходные цитаты").click()
            expect(page.get_by_text("Country list not provided")).to_be_visible()
            page.get_by_text("Зафиксировать результат отклика").click()
            page.get_by_label("Результат", exact=True).select_option("interview")
            page.get_by_role("button", name="Сохранить результат").click()
            expect(page.get_by_text("Результат сохранён с резюме и версией оценки")).to_be_visible()
            page.get_by_role("button", name="Все сохранённые, резервные и исключённые").click()
            page.get_by_label("Категория", exact=True).select_option("excluded")
            page.locator(".search-result > summary").first.click()
            expect(page.get_by_text("Дата публикации неизвестна", exact=True).last).to_be_visible()
            page.get_by_role("button", name="Переоценить сохранённые").click()
            expect(page.get_by_text("Сохранённые вакансии переоценены по текущему профилю")).to_be_visible()
            page.get_by_text("Направления, матрица запросов и бюджет поиска", exact=True).click()
            page.get_by_label("Бюджет страниц источника", exact=True).fill("40")
            page.get_by_role("button", name="Сохранить матрицу поиска").click()
            expect(page.get_by_text("Матрица сохранена для следующих запусков")).to_be_visible()
            page.get_by_role("button", name="Настроить", exact=True).click()
            expect(page.get_by_role("combobox", name="Направление", exact=True)).to_have_value("frontend")
            page.get_by_role("combobox", name="Направление", exact=True).select_option("applied_ai")
            page.get_by_text("Все параметры ·", exact=False).click()
            page.get_by_role("combobox", name="Платформа", exact=True).select_option("linkedin")
            expect(page.get_by_role("combobox", name="Платформа", exact=True)).to_have_value("linkedin")
            page.get_by_role("button", name="Отмена", exact=True).click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name + " horizontal overflow"
            page.screenshot(path=str(output / f"scoring-{name}.png"), full_page=True)
            page.close()
        browser.close()
    assert not errors, errors
    assert sum(action == "run-all" for action, _ in actions) == 2
    assert sum(action == "outcome" for action, _ in actions) == 2
    assert all(body["status"] == "interview" for action, body in actions if action == "outcome")
    print(json.dumps({"criteria": 10, "range": True, "archive": True, "reevaluate": True, "policy": True,
        "outcomes": True, "direction_and_linkedin_filters": True, "desktop_and_mobile": True, "external_actions": 0, "errors": errors}))


if __name__ == "__main__":
    main()
