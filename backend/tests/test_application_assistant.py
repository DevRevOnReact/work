import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from test_assessment_pipeline import install
from test_matching_v3 import job

from jobpilot.api import app
from jobpilot.application_assistant import (
    DEFAULT_QUESTION,
    GeneratedField,
    answer_errors,
    evidence_text,
    generate_application,
    prepare_application,
    project_evidence,
    resolve_listing,
    static_answer,
)
from jobpilot.config import settings
from jobpilot.db import session
from jobpilot.domain import Profile
from jobpilot.models import Candidate, ReplyDraft
from jobpilot.reply_assistant import AssistantError, DraftInput
from jobpilot.searches import make_results
from jobpilot.vacancy_inspector import (
    greenhouse_api_url,
    greenhouse_questions,
    html_questions,
    inspect_listing,
    question,
    readonly_request,
    text_questions,
)


def setup(db):
    saved = install(db)
    vacancy = job().model_copy(update={"description": job().description + "\n" + "Complete role detail. " * 200 +
        "\nApplication questions\nDescribe a project using React?\nWhat are your salary expectations?\nAre you authorized to work in the United States?"})
    result, _ = make_results(db, saved, [vacancy], persist=True)
    candidate = db.get(Candidate, 1)
    candidate.facts = {**candidate.facts, "full_name": "Jane Doe", "email": "jane@example.invalid"}
    db.commit()
    request = DraftInput(id=uuid4(), question=DEFAULT_QUESTION, mode="application", vacancy_id=result[0]["vacancy_id"], resume_id=saved.resume_id)
    info = {"listing": vacancy.model_dump(mode="json"), "questions": text_questions(vacancy.description), "status": "source_confirmed",
        "source_url": vacancy.canonical_url, "note": "Fixture source"}
    return request, info


def model_reply(url, **kwargs):
    payload = json.loads(kwargs["json"]["messages"][1]["content"])
    facts = payload["verified_resume_facts"]
    key = next((k for k, text in facts.items() if "Built React" in text), None)
    answers = [{"id": q["id"], "answer": "I built React components, forms and API integrations with TypeScript.", "fact_ids": [key] if key else []}
               for q in payload["questions"]]
    return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": json.dumps({"answers": answers})}})


def test_full_saved_description_and_questions_reach_one_verified_resume(db):
    request, info = setup(db)
    context = prepare_application(db, request, info)
    assert len(context["vacancy"]["description"]) > 3000
    assert len(context["answers"]) == 4 and context["resume"]["id"] == str(request.resume_id)
    assert context["answers"][2]["status"] == "queued"
    assert context["answers"][3]["status"] == "needs_input"
    assert db.get(Candidate, 1).facts.get("active_resume_id") is None


def test_one_answer_per_question_and_no_style_variants(db, monkeypatch):
    request, info = setup(db)
    calls = []
    def reply(url, **kwargs):
        calls.append(kwargs["json"])
        return model_reply(url, **kwargs)
    monkeypatch.setattr(httpx, "post", reply)
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.invalid")
    result = generate_application(request, prepare_application(db, request, info))
    assert len(calls) == 1
    assert list(result["variants"]) == ["professional"]
    assert result["answers"][1]["status"] == "ready" and result["answers"][1]["evidence_ids"]
    assert "budget" in result["answers"][2]["answer"]
    assert result["answers"][3]["answer"] == ""


def test_unverified_tenure_and_unknown_question_ids_cannot_be_copied_as_facts(db, monkeypatch):
    request, info = setup(db)
    context = prepare_application(db, request, info)
    def hallucinate(url, **kwargs):
        payload = json.loads(kwargs["json"]["messages"][1]["content"])
        rows = [{"id": row["id"], "answer": "I have 20 years of Python experience.", "fact_ids": ["experience"]} for row in payload["questions"]]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": json.dumps({"answers": rows})}})
    monkeypatch.setattr(httpx, "post", hallucinate)
    result = generate_application(request, context)
    assert result["answers"][1]["status"] == "needs_input" and result["answers"][1]["answer"] == ""
    assert not result["answers"][1]["evidence_ids"]
    assert "20 years" not in result["variants"]["professional"]


@pytest.mark.parametrize("invented", [
    "I bring my seven years of software development experience to this role.",
    "At Northstar, I built a React editor. I documented Storybook components and mentored developers.",
    "At Northstar, I built a React editor. This project involved integrating Storybook components and mentoring developers.",
    "I built a React editor and documented Storybook components.",
    "The role aligns with my expertise in React and WCAG compliance.",
])
def test_valid_model_packet_with_false_tenure_or_project_scope_is_rejected(db, monkeypatch, invented):
    request, info = setup(db)
    request = request.model_copy(update={"question": "Describe one relevant project?"})
    context = prepare_application(db, request, info)
    context["facts"].update({"experience": "Documented total experience: 5.66 years.",
        "source.100": "Built a React editor.", "source.101": "Documented Storybook components and mentored developers."})
    context["fact_contexts"].update({"source.100": "Northstar", "source.101": "Meridian"})
    def hallucinate(url, **kwargs):
        payload = json.loads(kwargs["json"]["messages"][1]["content"])
        aliases = [key for key, value in payload["verified_resume_facts"].items()
                   if value in {context["facts"][key] for key in ("experience", "source.100", "source.101")}]
        rows = [{"id": row["id"], "answer": invented, "fact_ids": aliases} for row in payload["questions"]]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": json.dumps({"answers": rows})}})
    monkeypatch.setattr(httpx, "post", hallucinate)
    result = generate_application(request, context)
    assert result["answers"][1]["generation"] == "needs_input"
    assert result["answers"][1]["generation_issue"] == "unsupported_model_answer"
    assert result["answers"][1]["answer"] != invented


def test_profile_declarations_are_exact_and_options_are_not_inferred():
    profile = Profile(location="Batumi, Georgia", email="jane@example.invalid", work_authorization={"United States": False})
    assert static_answer(question("Email"), profile, {})[0] == profile.email
    assert static_answer(question("Are you authorized to work in the United States?"), profile, {})[0] == "No"
    assert static_answer(question("Will you now or in future require sponsorship?"), profile, {})[0] == ""
    assert static_answer(question("What is your current age?", options=["Under 30", "30+"]), profile, {})[0] == ""
    assert static_answer(question("Which country do you intend to work from?"), profile, {})[0] == ""
    profile.notice_period, profile.salary_expectation = "Две недели", "От 90 тысяч долларов"
    assert static_answer(question("Notice period"), profile, {})[0] == ""
    assert static_answer(question("Salary expectations"), profile, {})[0] == ""


def test_duration_answers_use_the_requested_scope_and_never_substitute_total_tenure():
    profile = Profile(evidence={"experience": {"software_years": 5.7}, "skills": {"React": [
        {"duration_years": 2, "duration_kind": "explicit", "quote": "Used React for 2 years."}]}})
    assert static_answer(question("How many years of Python experience?"), profile, {})[0] == ""
    assert static_answer(question("How many years with React?"), profile, {})[0] == "2 years with React."
    assert static_answer(question("How many years in software engineering?", kind="number"), profile, {})[0] == "5.7"
    assert static_answer(question("How do you prevent race conditions in an API?"), profile, {})[0] is None
    assert static_answer(question("Explain authorization in FastAPI"), profile, {})[0] is None


def test_grouped_fields_preserve_questions_options_and_skip_hidden_controls():
    rows = html_questions('''<form><div class="ashby-application-form-field-entry"><label>Name<input name="name" required></label></div>
      <fieldset><div>What is your current age?</div><div class="ashby-application-form-input-radio-group-option"><input type="radio" name="age" id="a"><label for="a">Under 30</label></div>
      <div class="ashby-application-form-input-radio-group-option"><input type="radio" name="age" id="b"><label for="b">30+</label></div></fieldset>
      <fieldset><div>Tracking</div><input type="hidden" name="tracking"></fieldset></form>''')
    assert len(rows) == 2 and rows[0]["required"]
    assert rows[1]["question"] == "What is your current age?" and rows[1]["options"] == ["Under 30", "30+"]


def test_greenhouse_question_api_keeps_options_files_and_consent():
    rows = greenhouse_questions({"questions": [{"label": "Resume", "required": True, "fields": [{"name": "resume", "type": "input_file"}]},
        {"label": "Work authorization?", "required": True, "fields": [{"name": "auth", "type": "multi_value_single_select", "values": [{"label": "Yes"}, {"label": "No"}]}]}],
        "location_questions": [{"label": "Latitude", "fields": [{"name": "lat", "type": "input_hidden"}]}], "data_compliance": [{"requires_processing_consent": True}]})
    assert len(rows) == 3 and rows[0]["type"] == "input_file"
    assert rows[1]["options"] == ["Yes", "No"] and rows[2]["type"] == "checkbox"


def test_readonly_inspection_rejects_mutations_uploads_internal_hosts_and_unknown_queries():
    host = "jobs.ashbyhq.com"
    assert readonly_request("https://jobs.ashbyhq.com/example/id", "GET", None, host)
    assert not readonly_request("http://127.0.0.1/secret", "GET", None, host)
    assert not readonly_request("https://api.ashbyhq.com/applicationForm.submit", "POST", "{}", host)
    assert not readonly_request("https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPostingApplicationForm", "POST", '{"query":"mutation { submit }"}', host)
    assert not readonly_request("https://jobs.ashbyhq.com/api/non-user-graphql?op=submit", "POST", '{}', host)
    assert readonly_request("https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPostingApplicationForm", "POST", '{}', host)


def test_unsupported_source_keeps_real_description_questions_without_inventing_fields():
    output = inspect_listing(job().model_copy(update={"description": "Our company asks: Why not join us?"}))
    assert output["status"] == "description_only" and output["questions"] == []


def test_source_reader_is_bounded_and_only_accepts_the_same_job_id(monkeypatch):
    original = httpx.Client
    fixture = {"id": 123, "content": "<p>Current complete description</p>", "questions": [{"label": "Describe your React experience", "required": True,
        "fields": [{"name": "question_1", "type": "textarea"}]}]}
    calls = []
    def read(request):
        calls.append(request)
        return httpx.Response(200, json=fixture)
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(read), **kwargs))
    listing = job().model_copy(update={"provider": "greenhouse", "external_id": "example:123"})
    result = inspect_listing(listing)
    assert result["status"] == "source_confirmed" and len(result["questions"]) == 1
    assert result["description"] == "Current complete description"
    assert calls[0].method == "GET" and calls[0].url.host == "boards-api.greenhouse.io"
    fixture["id"] = 999
    assert inspect_listing(listing)["status"] == "unavailable"


def test_aggregator_links_resolve_to_the_same_fixed_primary_question_api():
    listing = job().model_copy(update={"provider": "himalayas", "application_url": "https://job-boards.greenhouse.io/example/jobs/123"})
    assert greenhouse_api_url(listing) == "https://boards-api.greenhouse.io/v1/boards/example/jobs/123?questions=true"
    assert greenhouse_api_url(listing.model_copy(update={"application_url": "https://boards.eu.greenhouse.io/example/jobs/123"})) == "https://boards-api.eu.greenhouse.io/v1/boards/example/jobs/123?questions=true"
    assert greenhouse_api_url(listing.model_copy(update={"application_url": "https://evil.example/example/jobs/123"})) is None


def test_model_cannot_attach_answers_to_different_or_duplicate_question_ids(db, monkeypatch):
    request, info = setup(db)
    def wrong_ids(url, **kwargs):
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": json.dumps({"answers": [
            {"id": "wrong", "answer": "My answer", "fact_ids": []}]})}})
    monkeypatch.setattr(httpx, "post", wrong_ids)
    result = generate_application(request, prepare_application(db, request, info))
    assert result["answers"][1]["status"] == "needs_input" and result["answers"][1]["answer"] == ""
    assert "My answer" not in str(result)


def test_model_timeout_never_marks_source_quotes_as_answers(db, monkeypatch):
    request, info = setup(db)
    snapshots = []
    def unavailable(url, **kwargs):
        assert snapshots and not snapshots[0]["answers"][0]["answer"]
        assert not snapshots[0]["answers"][1]["answer"]
        raise httpx.ReadTimeout("Model unavailable")
    monkeypatch.setattr(httpx, "post", unavailable)
    result = generate_application(request, prepare_application(db, request, info), snapshots.append)
    opening, professional, salary, legal = result["answers"]
    assert opening["status"] == professional["status"] == "needs_input"
    assert professional["generation"] == "needs_input" and professional["generation_issue"] == "model_unavailable"
    assert not professional["evidence_ids"] and not professional["answer"]
    assert salary["status"] == "ready" and "budget" in salary["answer"]
    assert legal["status"] == "needs_input" and not legal["answer"]
    assert result["progress"]["done"] == result["progress"]["total"]


def test_inline_fact_ids_and_broken_json_fragments_never_appear_as_answers(db, monkeypatch):
    request, info = setup(db)
    def corrupt(url, **kwargs):
        payload = json.loads(kwargs["json"]["messages"][1]["content"])
        rows = [{"id": q["id"], "answer": 'An invented claim [source.5] “}, {', "fact_ids": []} for q in payload["questions"]]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": json.dumps({"answers": rows})}})
    monkeypatch.setattr(httpx, "post", corrupt)
    result = generate_application(request, prepare_application(db, request, info))
    assert "invented claim" not in str(result) and "“}, {" not in str(result)
    assert not result["answers"][1]["answer"] and not result["answers"][1]["evidence_ids"]


def test_unrelated_resume_facts_do_not_become_an_answer_to_a_different_profession(db, monkeypatch):
    request, info = setup(db)
    request = request.model_copy(update={"question": "Describe your experience performing cardiac surgery?"})
    monkeypatch.setattr(httpx, "post", lambda *a, **k: (_ for _ in ()).throw(httpx.ReadTimeout("Offline")))
    result = generate_application(request, prepare_application(db, request, info))
    surgery = next(c for c in result["answers"] if "cardiac" in c["question"])
    assert surgery["status"] == "needs_input" and surgery["answer"] == "" and not surgery["evidence_ids"]


def test_schedule_is_a_choice_and_project_gets_targeted_repair(db, monkeypatch):
    request, info = setup(db)
    info["questions"] = []
    request = request.model_copy(update={"question": "Preferred arrangement: full-time or part-time\n"
        "A short description of your most relevant project: what it was, what you built, and what the hard part was"})
    context = prepare_application(db, request, info)
    context["facts"] = {"source.1": "Digital Control Technology | Full-Stack Developer",
                        "source.2": "Built CRM reporting APIs with Python and Flask.",
                        "source.3": "Tuned slow queries and cached frequent reads."}
    context["fact_contexts"] = {key: "Digital Control Technology" for key in context["facts"]}
    calls = []
    opening = "I’m interested in the reporting work on your engineering team."
    improved = ("I built a Flask API for CRM reports. The hard part was keeping frequent reads fast. "
                "I tuned the slow queries and cached repeated reads.")
    def reply(url, **kwargs):
        payload = json.loads(kwargs["json"]["messages"][1]["content"])
        calls.append(payload)
        facts = payload["verified_resume_facts"]
        assert context["facts"]["source.1"] not in facts.values()
        ids = list(facts)
        if len(calls) == 1:
            assert len(payload["questions"]) == 2
            assert "hard part" in payload["questions"][1]["requirements"]
            rows = [{"id": "q1", "answer": opening, "fact_ids": []},
                    {"id": "q2", "answer": "I built CRM reporting APIs with Python and Flask.", "fact_ids": ids}]
        else:
            assert len(payload["questions"]) == 1 and payload["questions"][0]["fix"]
            rows = [{"id": "q1", "answer": improved, "fact_ids": ids}]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": json.dumps({"answers": rows})}})
    monkeypatch.setattr(httpx, "post", reply)
    first, schedule, project = generate_application(request, context)["answers"]
    assert first["answer"] == opening and len(calls) == 2
    assert schedule["status"] == "needs_input" and not schedule["answer"]
    assert schedule["choices"][:2] == ["Full-time", "Part-time"]
    assert project["answer"] == improved and project["generation"] == "model"


def test_schedule_uses_explicit_preference_or_saved_answer():
    field = question("Do you prefer full-time or part-time?")
    assert static_answer(field, Profile(preferred_engagement="part-time"), {})[0] == "Part-time"
    assert static_answer(field, Profile(), {"do you prefer full time or part time": "Full-time"})[0] == "Full-time"


def test_application_approach_keeps_useful_plan_and_drops_past_employer_claim(db, monkeypatch):
    request, info = setup(db)
    request = request.model_copy(update={"question": "How would you improve the workflow?"})
    context = prepare_application(db, request, info)
    def mixed(url, **kwargs):
        payload = json.loads(kwargs["json"]["messages"][1]["content"])
        rows = [{"id": row["id"], "answer": "I would automate accessibility tests with Playwright. Leveraging my Storybook experience from Northstar, I would streamline reviews.", "fact_ids": []}
                for row in payload["questions"]]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": json.dumps({"answers": rows})}})
    monkeypatch.setattr(httpx, "post", mixed)
    result = generate_application(request, context)
    card = next(c for c in result["answers"] if c.get("answer_mode") == "approach")
    assert card["answer"] == "I would automate accessibility tests with Playwright."
    assert card["generation"] == "model" and not card["evidence_ids"]


def test_pdf_line_wraps_preserve_complete_project_examples_without_joining_bullets():
    text = "PROJECTS\n• Built a React editor for turning a personal message into a song,\nchoosing a musical style, and reviewing generated content.\n• Added API validation.\n\nSKILLS\nReact, TypeScript"
    restored = evidence_text(text)
    assert 'song, choosing a musical style, and reviewing generated content.' in restored
    assert '\nAdded API validation.' in restored and '\nSKILLS\n' in restored


def test_untrusted_url_is_not_fetched_and_unknown_vacancy_is_rejected(db, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("No external fetch allowed"))
    request = DraftInput(id=uuid4(), question=DEFAULT_QUESTION, mode="application", vacancy_url="https://127.0.0.1/internal")
    with pytest.raises(AssistantError, match="не найдена"):
        resolve_listing(db, request)
    app.dependency_overrides[session] = lambda: db
    try:
        assert TestClient(app).post("/assistant", json=request.model_dump(mode="json")).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_worker_persists_progress_and_new_requests_do_not_reuse_answer_history(db, monkeypatch):
    import jobpilot.vacancy_inspector as inspector
    from jobpilot import reply_runtime as runtime
    request, info = setup(db)
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.invalid")
    monkeypatch.setattr(runtime, "SessionLocal", sessionmaker(db.get_bind(), expire_on_commit=False))
    monkeypatch.setattr(inspector, "inspect_listing", lambda job: info)
    calls = []
    def reply(url, **kwargs):
        calls.append(1)
        return model_reply(url, **kwargs)
    monkeypatch.setattr(httpx, "post", reply)
    first = runtime.enqueue(db, request, "app"); db.commit()
    assert runtime.process_one(); db.refresh(first)
    assert first.status == "ready" and first.result["progress"]["done"] == first.result["progress"]["total"]
    second = runtime.enqueue(db, request.model_copy(update={"id": uuid4()}), "app"); db.commit()
    assert runtime.process_one(); db.refresh(second)
    assert second.status == "ready" and len(calls) == 2


def test_profile_change_during_generation_invalidates_the_packet(db, monkeypatch):
    import jobpilot.vacancy_inspector as inspector
    from jobpilot import reply_runtime as runtime
    request, info = setup(db)
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.invalid")
    monkeypatch.setattr(runtime, "SessionLocal", sessionmaker(db.get_bind(), expire_on_commit=False))
    monkeypatch.setattr(inspector, "inspect_listing", lambda job: info)
    def change_profile(url, **kwargs):
        candidate = db.get(Candidate, 1)
        candidate.version += 1; db.commit()
        return model_reply(url, **kwargs)
    monkeypatch.setattr(httpx, "post", change_profile)
    row = runtime.enqueue(db, request, "app"); db.commit()
    assert runtime.process_one(); db.refresh(row)
    assert row.status == "failed" and "Профиль изменился" in row.result["error"]
    assert "answers" not in row.result


def test_long_questionnaire_saves_progress_between_bounded_batches(db, monkeypatch):
    import jobpilot.vacancy_inspector as inspector
    from jobpilot import reply_runtime as runtime
    request, info = setup(db)
    request = request.model_copy(update={"question": "\n".join(f"Describe a React project example {i}" for i in range(23))})
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.invalid")
    factory = sessionmaker(db.get_bind(), expire_on_commit=False)
    monkeypatch.setattr(runtime, "SessionLocal", factory)
    monkeypatch.setattr(inspector, "inspect_listing", lambda job: info)
    progress = []
    def reply(url, **kwargs):
        with factory() as reader:
            current = reader.get(ReplyDraft, str(request.id))
            assert current.status == "working" and current.claimed_at is not None
            progress.append(current.result["progress"]["done"])
        return model_reply(url, **kwargs)
    monkeypatch.setattr(httpx, "post", reply)
    row = runtime.enqueue(db, request, "app"); db.commit()
    assert runtime.process_one(); db.refresh(row)
    assert row.status == "ready" and len(progress) == 7 and progress == sorted(progress)
    assert len(row.result["answers"]) == 27 and row.result["progress"]["done"] == 27


def test_deleted_packet_is_not_restored_by_a_late_batch(db, monkeypatch):
    import jobpilot.vacancy_inspector as inspector
    from jobpilot import reply_runtime as runtime
    request, info = setup(db)
    monkeypatch.setattr(settings(), "assistant_model_url", "http://model.invalid")
    monkeypatch.setattr(runtime, "SessionLocal", sessionmaker(db.get_bind(), expire_on_commit=False))
    monkeypatch.setattr(inspector, "inspect_listing", lambda job: info)
    row = runtime.enqueue(db, request, "app"); db.commit()
    def delete(url, **kwargs):
        db.delete(row); db.commit()
        return model_reply(url, **kwargs)
    monkeypatch.setattr(httpx, "post", delete)
    assert runtime.process_one()
    assert db.get(ReplyDraft, str(request.id)) is None


def test_compact_history_only_transfers_full_selected_packet_and_keeps_legacy_clients(db):
    first_id, second_id = str(uuid4()), str(uuid4())
    for identity in (first_id, second_id):
        db.add(ReplyDraft(id=identity, status="ready", source="app", request={"question": "Detailed saved question", "mode": "application"},
            result={"vacancy": {"title": identity}, "answers": [{"answer": "Private packet text. " * 3000}]}))
    db.commit()
    app.dependency_overrides[session] = lambda: db
    try:
        client = TestClient(app)
        legacy = client.get("/assistant")
        compact = client.get(f"/assistant?compact=true&active={first_id}")
        assert compact.status_code == 200
        rows = {row["id"]: row for row in compact.json()["drafts"]}
        assert "answers" in rows[first_id]["result"] and not rows[first_id].get("summary")
        assert rows[second_id]["summary"] and "answers" not in rows[second_id]["result"]
        assert len(compact.content) < len(legacy.content) * .6
        assert all("answers" in row["result"] for row in legacy.json()["drafts"])
        assert client.get("/assistant?compact=true&active=invalid").status_code == 422
        current = client.get(f"/assistant?current_only=true&active={first_id}").json()["drafts"]
        assert len(current) == 1 and current[0]["id"] == first_id and "answers" in current[0]["result"]
        assert len(client.get("/assistant?current_only=true").json()["drafts"]) == 1
        assert not client.get(f"/assistant?current_only=true&active={uuid4()}").json()["drafts"]
    finally:
        app.dependency_overrides.clear()


def test_owner_questions_use_resume_and_vacancy(db, monkeypatch):
    request, info = setup(db)
    info["questions"] = []
    info["listing"]["description"] += "\nTake ownership of distributed systems."
    request = request.model_copy(update={"question": "The country and city you are currently located in (where the work will be performed)\nYour compensation expectations"})
    candidate = db.get(Candidate, 1)
    candidate.facts = {**candidate.facts, "location": "Batumi, Georgia"}
    db.commit()

    def reply(url, **kwargs):
        payload = json.loads(kwargs["json"]["messages"][1]["content"])
        assert payload["questions"][1]["answer_mode"] == "compensation_discussion"
        answers = [{"id": q["id"], "answer": "distributed systems", "fact_ids": []} for q in payload["questions"]]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"message": {"content": json.dumps({"answers": answers})}})

    monkeypatch.setattr(httpx, "post", reply)
    _, location, compensation = generate_application(request, prepare_application(db, request, info))["answers"]
    assert location["answer"] == "Batumi, Georgia"
    assert "distributed systems" in compensation["answer"] and compensation["generation"] == "model"


def test_profile_values_and_restricted_questions():
    profile = Profile(location="Georgia", resume_text="Jane Doe\nBatumi, Georgia | Remote EMEA\nSummary", salary_expectation="5000 USD/month")
    assert static_answer(question("Where are you currently based?"), profile, {})[0] == "Batumi, Georgia"
    assert static_answer(question("Your compensation expectations"), profile, {})[0] == "5000 USD/month"
    for label in ("Your current compensation", "Where are you based and do you require sponsorship?"):
        assert static_answer(question(label), profile, {})[0] == ""

def test_project_evidence_retains_nearby_problem_without_heading_or_other_company():
    profile = Profile(resume_text="Acme | Senior Developer\nBuilt a reporting API with Flask.\n"
                      "Slow queries blocked repeated reads.\nOther | Developer\nRemote work in a team.")
    evidence = project_evidence(profile, "Flask reporting")
    assert list(evidence.values()) == ["Built a reporting API with Flask.", "Slow queries blocked repeated reads."]


def test_difficulty_needs_support_and_one_company_even_for_owner_added_wording():
    card = {"question": "Your most relevant project and the hard part"}
    context = {"facts": {"source.1": "Built a reporting API with Flask.", "source.2": "Tuned slow queries."},
               "fact_contexts": {"source.1": "Acme", "source.2": "Other"}}
    candidate = GeneratedField(id="q1", answer="I built a Flask API for reporting. The hard part was reducing response times, so I tuned slow queries.",
                               fact_ids=["source.1"])
    assert "cite the constraint or problem, not just a stack" in answer_errors(candidate, card, context, "experience")
    candidate.fact_ids.append("source.2")
    assert "use one employer only" in answer_errors(candidate, card, context, "experience")
