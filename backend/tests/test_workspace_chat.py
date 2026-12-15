
from json import loads

import httpx
from test_vacancy_cv import cv_setup  # noqa: F401

from jobpilot import workspace_chat
from jobpilot.config import settings
from jobpilot.models import TopVacancy


def test_chat_uses_live_data_and_server_vacancies(request, monkeypatch):
    client, resume, _, _ = request.getfixturevalue("cv_setup")
    path = "/assistant/chat"
    assert client.post(path, json={"question": "  "}).status_code == 422
    assert client.post(path, json={"question": "Поиски"}).status_code == 503
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.test")
    row = TopVacancy(data={"company": "Acme", "title": "Engineer", "location": "Remote",
                           "canonical_url": "https://example.org", "description": "private description"},
                     score=89, resume_id=resume.id, favorite=False)
    monkeypatch.setattr(workspace_chat, "top_rows", lambda db, summary: [row])
    calls = []

    def answer(url, json, timeout):
        assert json["model"] == workspace_chat.MODEL
        content = json["messages"][1]["content"]
        assert "Jane Doe" not in content and "private description" not in content
        calls.append(loads(content))
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {
            "content": '{"message":"Посмотрите Acme","section":"top","vacancies":[1,1,99]}'}})

    monkeypatch.setattr(httpx, "post", answer)
    response = client.post(path, json={"question": "Есть вакансии?", "history": [
        {"question": "Что поискать?", "answer": "Python"}]})
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    assert len(response.json()["jobs"]) == 1
    assert response.json()["jobs"][0]["resume_id"] == resume.id
    assert calls[0]["workspace"]["searches"][0]["name"] == "Backend"
    assert calls[0]["history"][0]["answer"] == "Python"
    row.score = 94
    client.post(path, json={"question": "Оценка?"})
    assert calls[-1]["workspace"]["top"][0]["score"] == 94
