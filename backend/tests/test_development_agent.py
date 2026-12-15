import asyncio
import base64
import hashlib
import json
from contextlib import asynccontextmanager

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

    @asynccontextmanager
    async def send(self, method, url, **kwargs):
        assert url == "http://model.test/api/chat"
        prompts.append(json.loads(kwargs["json"]["messages"][1]["content"]))
        msg = {"message": {"content": next(actions).model_dump_json()}}
        yield httpx.Response(200, request=httpx.Request(method, url), json={**msg, "done": True})

    monkeypatch.setattr(httpx.AsyncClient, "stream", send)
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

    async def infer(client, context, job):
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

    @asynccontextmanager
    async def send(self, method, url, **kwargs):
        choices.append(kwargs["json"]["format"]["properties"]["action"]["enum"])
        msg = {"message": {"content": next(actions).model_dump_json()}}
        yield httpx.Response(200, request=httpx.Request(method, url), json={**msg, "done": True})

    monkeypatch.setattr(httpx.AsyncClient, "stream", send)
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


async def test_live_progress_and_single_call_edit(setup, monkeypatch):
    halfway, resume = asyncio.Event(), asyncio.Event()
    calls = []
    action = step("edit", code="    return 'done'")
    action.complete = True
    data = action.model_dump_json()

    async def chunks():
        yield b'{"message":{"content":" "},"done":false}\n'
        yield (json.dumps({"message": {"content": data[:-2]}, "done": False}) + "\n").encode()
        halfway.set()
        await resume.wait()
        yield json.dumps({"message": {"content": data[-2:]}, "done": True}).encode()

    @asynccontextmanager
    async def stream(self, method, url, **kwargs):
        calls.append(kwargs["json"])
        yield httpx.Response(200, request=httpx.Request(method, url), content=chunks())

    monkeypatch.setattr(httpx.AsyncClient, "stream", stream)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        key = (await client.post(PATH, json={"instruction": "Update example.py"})).json()["id"]
        try:
            await asyncio.wait_for(halfway.wait(), timeout=3)
            partial = (await client.get(PATH + "/" + key)).json()
            assert partial["state"] == "running" and partial["result"] is None
            assert partial["progress"]["characters"] == len(data) - 1
            assert partial["progress"]["step"] == 1 and partial["steps"][-1] == "Готовлю правку"
            assert "return 'done'" not in str(partial)
            assert len(partial["steps"]) == len(partial["progress"]["times"])
        finally:
            resume.set()
            await agent.jobs[key].task
        final = (await client.get(PATH + "/" + key)).json()
        assert final["state"] == "ready" and final["progress"]["files"] == [FILE]
        assert len(calls) == 1 and calls[0]["stream"]
        assert "finish" not in calls[0]["format"]["properties"]["action"]["enum"]
        assert "return 'done'" in final["result"]["files"][0]["text"]


@pytest.mark.parametrize("cancel", [False, True])
async def test_interrupted_stream_never_applies_or_locks(setup, monkeypatch, cancel):
    received = asyncio.Event()

    async def chunks():
        edit = step("edit", code="    return 'unfinished'")
        edit.complete = True
        yield (json.dumps({"message": {"content": edit.model_dump_json()}, "done": False}) + "\n").encode()
        received.set()
        if cancel:
            await asyncio.sleep(60)

    @asynccontextmanager
    async def stream(self, method, url, **kwargs):
        yield httpx.Response(200, request=httpx.Request(method, url), content=chunks())

    monkeypatch.setattr(httpx.AsyncClient, "stream", stream)
    job = agent.Job("Update example.py")
    task = asyncio.create_task(agent.run("stream", job, None))
    await asyncio.wait_for(received.wait(), timeout=3)
    if cancel:
        task.cancel()
    await task
    assert job.state == ("cancelled" if cancel else "failed")
    assert not job.result and not agent._lock.locked()


async def test_invalid_final_edit_requires_repair(setup, monkeypatch):
    broken = step("edit", code="    return (")
    broken.complete = True
    repaired = step("edit", code="    return 42")
    repaired.complete = True
    actions = iter([broken, repaired])

    async def infer(client, context, job):
        return next(actions)

    monkeypatch.setattr(agent, "infer", infer)
    job = agent.Job("Update example.py")
    await agent.run("fix", job, None)
    assert job.state == "ready" and job.step == 2
    assert "return 42" in job.result["files"][0]["text"]
    assert any("отклонена" in value for value in job.steps)


async def test_waiting_cancel_does_not_release_another_generation(setup):
    job = agent.Job("Update example.py")
    assert agent._lock.acquire(blocking=False)
    try:
        task = asyncio.create_task(agent.run("queued", job, None))
        async with asyncio.timeout(3):
            while not job.step:
                await asyncio.sleep(0.01)
        assert "другую генерацию" in job.steps[-1] and job.characters == 0
        task.cancel()
        await task
        assert job.state == "cancelled" and agent._lock.locked()
    finally:
        agent._lock.release()


@pytest.mark.parametrize("fallback", [True, False])
async def test_model_selection_and_benchmark_isolation(setup, monkeypatch, fallback):
    calls = []

    @asynccontextmanager
    async def stream(self, method, url, **kwargs):
        body = kwargs["json"]
        calls.append(body["model"])
        response = {"message": {"content": step("clarify").model_dump_json()}, "done": True}
        if len(calls) == 1:
            assert "think" not in body
        yield httpx.Response(404 if len(calls) == 1 else 200, request=httpx.Request(method, url), json=response)

    monkeypatch.setattr(httpx.AsyncClient, "stream", stream)
    job = agent.Job("Update example.py", model="qwen2.5-coder:7b", fallback=fallback)
    await agent.run("check", job, None)
    assert calls == ["qwen2.5-coder:7b"] + ([agent.MODEL] if fallback else [])
    assert job.state == ("clarify" if fallback else "failed")


async def test_switch_once_after_invalid_edits(setup, monkeypatch):
    calls = []

    async def infer(client, context, job):
        calls.append(job.model)
        if job.model != agent.MODEL:
            return step("edit", code="    return (")
        edit = step("edit", code="    return 42")
        edit.complete = True
        return edit

    monkeypatch.setattr(agent, "infer", infer)
    job = agent.Job("Update example.py", model="qwen3.5:4b")
    await agent.run("check", job, None)
    assert calls == ["qwen3.5:4b", "qwen3.5:4b", agent.MODEL]
    assert job.state == "ready"


async def test_abort_create_before_code_and_retry_as_edit(setup, monkeypatch):
    attempts = []

    async def chunks():
        yield (json.dumps({"message": {"content": '{"action":"create",'}}) + "\n").encode()
        yield (json.dumps({"message": {"content": '"path":"' + FILE + '",'}}) + "\n").encode()
        pytest.fail("Must stop before generating code")

    @asynccontextmanager
    async def stream(self, method, url, **kwargs):
        attempts.append(kwargs["json"]["format"]["properties"]["action"]["enum"])
        req = httpx.Request(method, url)
        if len(attempts) == 1:
            yield httpx.Response(200, request=req, content=chunks())
        else:
            edit = step("edit", code="    return 42")
            edit.complete = True
            yield httpx.Response(200, request=req, json={"message": {"content": edit.model_dump_json()}, "done": True})

    monkeypatch.setattr(httpx.AsyncClient, "stream", stream)
    job = agent.Job("Update example.py")
    await agent.run("collision", job, None)
    assert "create" in attempts[0] and "create" not in attempts[1]
    assert job.state == "ready" and job.step == 2
