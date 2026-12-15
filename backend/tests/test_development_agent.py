import asyncio
import base64
import hashlib
import json

import httpx
import pytest

from jobpilot import development_agent as agent
from jobpilot.api import app
from jobpilot.config import settings

PATH = "/assistant/develop/tasks"
FILE = "backend/jobpilot/example.py"
SOURCE = b"def label():\n    return 'old'\n"
SHA = hashlib.sha1(b"blob %d\0" % len(SOURCE) + SOURCE).hexdigest()


def step(action, path=FILE, code="", start=2, end=2):
    return agent.Action(action=action, path=path, code=code, start=start, end=end, message="Результат")


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    monkeypatch.setattr(settings(), "auth_required", False)
    monkeypatch.setattr(agent, "jobs", {})

    async def github(client, suffix):
        if suffix == "/commits/main":
            return {"sha": "base", "commit": {"tree": {"sha": "tree"}}}
        if suffix == "/git/trees/tree?recursive=1":
            return {"truncated": False, "tree": [{"path": FILE, "sha": SHA, "size": len(SOURCE), "mode": "100644", "type": "blob"}]}
        assert suffix == "/git/blobs/" + SHA
        return {"content": base64.b64encode(SOURCE).decode()}

    monkeypatch.setattr(agent, "github", github)


async def test_agent_repairs_draft_and_continues(setup, monkeypatch):
    actions = iter([step("finish"), step("read", start=1), step("edit", code="  return ("),
                    step("edit", code="    return 'new'"),
                    step("create", "backend/tests/test_example.py", "def test_example():\n    assert True"),
                    step("finish"), step("read"), step("edit", code="    return 'updated'"), step("finish")])
    prompts = []

    async def send(self, url, **kwargs):
        assert url == "http://model.test/api/chat"
        prompts.append(json.loads(kwargs["json"]["messages"][1]["content"]))
        msg = {"message": {"content": next(actions).model_dump_json()}}
        return httpx.Response(200, request=httpx.Request("POST", url), json=msg)

    monkeypatch.setattr(httpx.AsyncClient, "post", send)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.request("POST", PATH, json={"instruction": "Измени подпись и добавь тест"})
        assert response.status_code == 202
        key = response.json()["id"]
        await agent.jobs[key].task
        result = (await client.get(PATH + "/" + key)).json()
        assert result["state"] == "ready", result
        assert "No change" in prompts[1]["history"][0]
        assert "Rejected" in prompts[3]["history"][-1]
        assert "return 'old'" in prompts[3]["source"]
        files = result["result"]["files"]
        assert len(files) == 2 and files[1]["original"] == ""
        assert files[0]["text"] == "def label():\n    return 'new'\n"
        follow = await client.request("POST", PATH, json={"instruction": "Уточни", "previous": key})
        job = agent.jobs[follow.json()["id"]]
        await job.task
        assert job.state == "ready"
        assert "return 'new'" in prompts[-2]["source"]
        assert "return 'updated'" in job.result["files"][0]["text"]
        assert files[0]["original"] == SOURCE.decode()


async def test_cancel_and_auth(setup, monkeypatch):
    async def wait(*args):
        await asyncio.sleep(60)
    monkeypatch.setattr(agent, "infer", wait)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        body = {"instruction": "Обнови интерфейс"}
        monkeypatch.setattr(settings(), "auth_required", True)
        assert (await client.post(PATH, json=body)).status_code == 401
        monkeypatch.setattr(settings(), "auth_required", False)
        assert (await client.post(PATH, json={"instruction": "github_pat_fake"})).status_code == 422
        key = (await client.post(PATH, json=body)).json()["id"]
        assert (await client.post(PATH, json=body)).status_code == 429
        assert (await client.delete(PATH + "/" + key)).status_code == 200
        assert (await client.get(PATH + "/" + key)).json()["state"] == "cancelled"


@pytest.mark.parametrize("path", ["frontend/app/../.env", ".github/workflows/build.yml", FILE, "backend/jobpilot/.env.py"])
async def test_reject_invalid_create_and_blind_edit(setup, path):
    ws = await agent.checkout(None, None)
    with pytest.raises(ValueError):
        await ws.change(step("create", path, "x = 1"))
    with pytest.raises(ValueError):
        await ws.change(step("edit", FILE, "x = 1"))
    assert not ws.changed


@pytest.mark.skipif(not agent.TS.exists(), reason="Frontend dependencies are installed in the web build")
def test_typescript_parser():
    agent.validate("frontend/app/page.tsx", "const message = <div>Hello</div>")
    with pytest.raises(ValueError, match="Line 1"):
        agent.validate("frontend/app/page.tsx", "const message = <div>Hello")


async def test_partial_draft_survives_timeout_and_is_not_ready(setup, monkeypatch):
    actions = iter([step("read", start=1), step("edit", code="    return 'checkpoint'")])

    async def infer(client, context):
        action = next(actions, None)
        if action is None:
            raise TimeoutError
        return action

    monkeypatch.setattr(agent, "infer", infer)
    job = agent.Job("Update")
    await agent.run("test", job, None)
    assert job.state == "failed"
    assert "checkpoint" in job.result["files"][0]["text"]
    continued = await agent.checkout(None, job)
    assert "checkpoint" in continued.current[FILE]
    assert continued.original[FILE] == SOURCE.decode()


@pytest.mark.parametrize("ignores_limit", [False, True])
async def test_repeated_read_requires_action(setup, monkeypatch, ignores_limit):
    read = step("read", start=1)
    actions = iter([read, read, read if ignores_limit else step("edit", code="    return 'new'"), step("finish")])
    choices = []

    async def send(self, url, **kwargs):
        choices.append(kwargs["json"]["format"]["properties"]["action"]["enum"])
        msg = {"message": {"content": next(actions).model_dump_json()}}
        return httpx.Response(200, request=httpx.Request("POST", url), json=msg)

    monkeypatch.setattr(httpx.AsyncClient, "post", send)
    job = agent.Job("Исправь подпись")
    await agent.run("loop", job, None)
    assert sum(line.startswith("Изучаю") for line in job.steps) == 1
    assert set(choices[2]) == {"edit", "create", "clarify"}
    if ignores_limit:
        assert len(choices) == 3
        assert job.state == "failed" and "повторяет" in job.summary
    else:
        assert "read" in choices[3]
        assert job.state == "ready"
        assert "return 'new'" in job.result["files"][0]["text"]


async def test_vacancy_request_prefetches_ui_and_api(setup):
    ws = await agent.checkout(None, None)
    ui = "frontend/components/vacancy-cv.tsx"
    api = "backend/jobpilot/cv_api.py"
    paths = ["backend/jobpilot/models.py", api, ui, "frontend/components/vacancy-reply-link.tsx",
             "backend/tests/test_vacancy_cv.py"]
    ws.entries = {p: {**ws.entries[FILE], "path": p} for p in paths}
    snippet = await agent.seed_context(None, ws, paths, "Добавлять по ссылке вакансию и генерировать cv")
    assert set(ws.windows) == {ui, api}
    assert ui in snippet and api in snippet
