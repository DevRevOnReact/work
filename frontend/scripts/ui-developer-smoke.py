"""Intercept all GitHub and model operations. No real credentials or writes."""
import base64
import sys

from playwright.sync_api import expect, sync_playwright


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3000"
    path = "frontend/components/vacancy-cv.tsx"
    fixture = "local-browser-fixture"
    writes = []
    head = "initial"

    def route_api(route):
        req = route.request
        if req.method == "OPTIONS":
            route.fulfill(status=204, headers={"Access-Control-Allow-Origin": base,
                "Access-Control-Allow-Headers": "authorization,content-type", "Access-Control-Allow-Methods": "GET,POST"})
            return
        if req.url.startswith(base):
            assert fixture not in req.post_data
            assert req.post_data_json["files"][0]["text"] == "Title\nFooter"
            result = {"message": "Обновил заголовок", "edits": [
                {"path": path, "start": 1, "end": 1, "replacement": "Заголовок"}]}
        elif req.method == "POST":
            assert req.headers["authorization"] == "Bearer " + fixture
            writes.append((req.url.split("/work/")[1], req.post_data_json))
            result = {"sha": "object", "number": 41}
        elif req.url.endswith("/commits/main"):
            result = {"sha": head, "commit": {"tree": {"sha": "tree"}}}
        elif "trees/" in req.url:
            result = {"tree": [{"path": path, "sha": "file", "type": "blob", "size": 12, "mode": "100644"}]}
        else:
            result = {"encoding": "base64", "content": base64.b64encode(b"Title\nFooter").decode()}
        route.fulfill(json=result, headers={"Access-Control-Allow-Origin": base})

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 800})
        page.set_default_timeout(8000)
        page.route("https://api.github.com/**", route_api)
        page.route("**/api/backend/assistant/develop", route_api)
        starts = []
        finished = False

        def task_api(route):
            if route.request.method == "POST":
                starts.append(route.request.post_data_json)
                route.fulfill(status=202, json={"id": "a" * 32})
                return
            route.fulfill(json={
                "state": "ready" if finished else "running",
                "steps": ["Ищу связанные файлы"], "instruction": starts[0]["instruction"],
                "summary": "Заголовок обновлён", "result": {"sha": "initial", "tree": "tree",
                "files": [{"path": path, "original": "Title", "text": "Заголовок", "mode": "100644"}]}
                if finished else None})

        page.route("**/api/backend/assistant/develop/tasks**", task_api)
        page.goto(base + "/chat?mode=develop")
        expect(page.get_by_label("Добавить файл")).to_have_count(0)
        page.get_by_label("Задача по коду").fill("Обнови заголовок")
        page.get_by_label("Отправить задачу").click()
        expect(page.get_by_role("status")).to_contain_text("Ищу связанные файлы")
        finished = True
        page.reload()
        expect(page.get_by_text("Черновик готов", exact=True)).to_be_visible()
        expect(page.locator("pre:visible")).to_have_count(0)
        assert starts == [{"instruction": "Обнови заголовок"}] and not writes
        page.get_by_text("Проверить и создать PR").click()
        page.locator("dialog summary").click()
        expect(page.locator("dialog .dev-after")).to_contain_text("Заголовок")
        page.keyboard.press("Escape")
        page.get_by_text("Ручной режим", exact=True).click()
        task = "сделай добавление ссылки на вакансию для которой хочу сгенерировать cv"
        page.get_by_label("Задача по коду").fill(task)
        page.get_by_label("Отправить задачу").click()
        page.get_by_text("Отклонить", exact=True).click()
        page.get_by_label("Убрать " + path).click()
        page.get_by_label("Добавить файл").select_option(path)
        expect(page.locator("summary")).to_be_visible()
        page.get_by_label("Задача по коду").fill("Измени заголовок")
        page.get_by_label("Отправить задачу").click()
        page.get_by_text("Принять в черновик").click()
        assert not writes
        head = "newer"
        for stale in (True, False):
            page.get_by_text("Проверить и создать PR").click()
            expect(page.locator("dialog .dev-after")).to_contain_text("Заголовок")
            page.get_by_label("Токен GitHub").fill(fixture)
            page.get_by_text("Создать черновик PR", exact=True).click()
            if stale:
                expect(page.locator(".hui [role=alert]")).to_contain_text("main изменилась")
                assert not writes
                head = "initial"
        expect(page.get_by_text("Открыть Pull Request и проверки")).to_have_attribute(
            "href", "https://github.com/DevRevOnReact/work/pull/41")
        assert [k for k, _ in writes] == ["git/trees", "git/commits", "git/refs", "pulls"]
        assert writes[0][1]["tree"][0]["content"] == "Заголовок\nFooter"
        assert writes[1][1]["parents"] == ["initial"]
        assert writes[2][1]["ref"].startswith("refs/heads/huihui/")
        assert writes[3][1]["draft"] and writes[3][1]["base"] == "main"
        assert fixture not in page.evaluate("JSON.stringify([localStorage,sessionStorage])")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        offline = browser.new_page()
        offline.set_default_timeout(5000)
        pending = []
        offline.route("https://api.github.com/**", lambda route: pending.append(route))
        def consult(route):
            assert route.request.post_data_json["files"] == []
            route.fulfill(json={"message": "План без кода", "edits": []})
        offline.route("**/api/backend/assistant/develop", consult)
        offline.goto(base + "/chat?mode=develop&manual=1")
        composer = offline.get_by_label("Задача по коду")
        composer.fill(task)
        composer.press("Enter")
        offline.get_by_text("Отменить запрос", exact=True).click()
        expect(composer).to_have_value(task)
        expect(composer).to_be_enabled()
        pending[0].abort()
        expect(offline.get_by_text("Повторить загрузку GitHub")).to_be_visible()
        offline.get_by_label("Отправить задачу").click()
        expect(offline.get_by_text("План без кода")).to_be_visible()
        expect(offline.get_by_text("Принять в черновик")).to_have_count(0)
        offline.route("https://api.github.com/**", route_api)
        offline.get_by_text("Повторить загрузку GitHub").click()
        expect(offline.get_by_label("Добавить файл")).to_be_visible()
        browser.close()
        print("Developer preview, stale revision, branch, draft PR and storage checks passed")


if __name__ == "__main__":
    main()
