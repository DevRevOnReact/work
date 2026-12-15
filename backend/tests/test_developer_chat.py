import json

import httpx
import pytest
from fastapi.testclient import TestClient

from jobpilot.api import app
from jobpilot.config import settings

PATH = "/assistant/develop"
FILE = "frontend/app/chat/page.tsx"
BODY = {"instruction": "Исправь заголовок", "files": [{"path": FILE, "first": 7, "text": "  old\n  title"}]}
EDIT = {"path": FILE, "start": 7, "end": 8, "replacement": "  new"}


@pytest.mark.parametrize("edits,status", [
    ([EDIT], 200), ([], 200), ([EDIT, EDIT], 422), ([{**EDIT, "start": 6}], 422),
    ([{**EDIT, "end": 10}], 422), ([{**EDIT, "path": "backend/jobpilot/api.py"}], 422),
])
def test_developer_ranges(monkeypatch, edits, status):
    monkeypatch.setattr(settings(), "auth_required", False)
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    content = json.dumps({"message": "Правка", "edits": edits})

    def reply(url, **kwargs):
        assert "7:   old" in kwargs["json"]["messages"][1]["content"]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": content}})

    monkeypatch.setattr(httpx, "post", reply)
    response = TestClient(app).post(PATH, json=BODY)
    assert response.status_code == status
    if status == 200:
        assert response.json()["edits"] == edits
        assert "no-store" in response.headers["cache-control"]


def test_developer_access(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(settings(), "auth_required", True)
    assert client.post(PATH, json=BODY).status_code == 401
    assert client.post("/telegram-mini" + PATH, json=BODY).status_code == 405
    monkeypatch.setattr(settings(), "auth_required", False)
    assert client.post(PATH, json={**BODY, "instruction": "github_pat_fake"}).status_code == 422
    assert client.post(PATH, json={**BODY, "files": BODY["files"] * 2}).status_code == 422


@pytest.mark.parametrize("edits,status", [([], 200), ([EDIT], 422)])
def test_developer_without_files_can_only_advise(monkeypatch, edits, status):
    monkeypatch.setattr(settings(), "auth_required", False)
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")

    def answer(url, **kwargs):
        assert json.loads(kwargs["json"]["messages"][1]["content"])["files"] == {}
        content = json.dumps({"message": "План", "edits": edits})
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": content}})

    monkeypatch.setattr(httpx, "post", answer)
    response = TestClient(app).post(PATH, json={"instruction": "Как добавить ссылку на вакансию?"})
    assert response.status_code == status
