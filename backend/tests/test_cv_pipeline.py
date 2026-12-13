import pytest
from jobpilot.cv_knowledge import records, retrieve
from jobpilot.cv_pipeline import final_review, prepare_context, requirements
from jobpilot.cv_retrieval import similarity
from jobpilot.cv_pdf import prepare_pdf
from jobpilot.cv_experience import ExperienceEdit, experience_facts
from jobpilot.cv_role import role_plan
from jobpilot.domain import Profile
from jobpilot.models import CVCaseCache
from test_tailoring import job
from test_vacancy_cv import cv_setup  # noqa: F401


def profile(body, name="Jane Doe", period="Jan 2023 - Mar 2025", key="a"):
    return Profile(
        full_name=name,
        active_resume_id=key,
        resume_text=f"{name}\nSoftware Engineer\nExperience\nExample | Developer\n{period}\n• {body}\nSkills\nPython",
    )


def test_retrieve_excludes_wrong_person_wrong_period_and_duplicate():
    p = profile("Developed Python APIs for billing.")
    other = profile("Tuned PostgreSQL queries and cached frequent reads.", key="b")
    v = job("PostgreSQL required.")
    for wrong in [
        other.model_copy(update={"full_name": "Other"}),
        profile("Cached PostgreSQL reports.", period="2020 - 2021", key="c"),
    ]:
        assert not retrieve(p, v, [wrong], {})[1]
    enriched, hits = retrieve(p, v, [other, other], {})
    assert len(hits) == 1
    assert "Tuned PostgreSQL" in enriched.resume_text and "Tuned PostgreSQL" not in p.resume_text
    assert similarity("Prevent duplicate payments", "Use idempotency keys") > 0


@pytest.mark.parametrize(
    ("title", "tech"),
    [
        ("Frontend Engineer", "React"),
        ("Full Stack Engineer", "PostgreSQL"),
        ("Backend Engineer", "FastAPI"),
        ("AI Engineer", "pgvector"),
        ("Agentic Engineer", "MCP"),
    ],
)
def test_skills_only_never_counts_as_experience(db, title, tech):
    v = job(f"Requirements:\n{tech} required.\nNice to have:\nDocker", title)
    p = profile("Built Python APIs with input validation.")
    enriched, trace = prepare_context(db, p, v, [], online=False)
    blocks, report, content = prepare_pdf(enriched, v, role_plan(enriched, v), [])
    final_review(trace, enriched, v, blocks, [], content)
    assert tech in requirements(v)["ats"]
    assert any(r["requirement"] == tech for r in trace["review"])
    assert report["quality"]["pages"] <= 2
    assert not any(r["demonstrated"] for r in trace["final_matrix"] if r["requirement"] == tech)


def test_owner_evidence_round_trip_and_explicit_link_to_pdf(db, cv_setup):
    client, resume, _, vacancy = cv_setup
    route = f"/resumes/{resume.id}/experience"
    data = client.get(route).json()
    body = {
        "version": data["version"],
        "resume_sha256": data["resume_sha256"],
        "cards": [
            {
                "anchor": data["anchors"][0]["id"],
                "project": "Invoices",
                "implementation": "Built a PostgreSQL invoice search with role-based access and pagination.",
                "result": "Billing staff can review outstanding balances.",
                "portfolio_url": "https://example.invalid/invoices",
            }
        ],
    }
    assert client.put(route, json=body).status_code == 200
    assert client.put(route, json=body).status_code == 409
    request = {"vacancy_url": vacancy.canonical_url, "resume_id": resume.id}
    report = client.post("/assistant/cv", json=request).json()
    assert "invoice search" in report["preview_text"]
    pipeline = report["pipeline"]
    required = [r for r in pipeline["matrix"] if r["modality"] == "required"]
    practice = next(r for r in report["quality"]["criteria"] if r["key"]=="practice")
    assert practice["score"] == round(10 * sum(r["demonstrated"] for r in required)/len(required), 1)
    row = next(x for x in pipeline["matrix"] if x["requirement"] == "PostgreSQL")
    assert row["demonstrated"] and "Invoices" in row["matches"][0]["projects"]
    trace = db.get(CVCaseCache, pipeline["id"]).projects[0]
    endpoint = "/assistant/cv/runs/" + pipeline["id"]
    assert client.get(endpoint).json()["final_matrix"] == pipeline["matrix"]
    assert client.get(endpoint).headers["cache-control"] == "private, no-store"
    assert client.get("/assistant/cv/runs/wrong").status_code == 404
    assert trace["retrieved"][0]["origin"] == "portfolio"
    assert trace["validation"]["sha256"] == report["document_sha256"]
    assert (
        client.post(
            "/assistant/cv/file",
            json={**request, "document_sha256": report["document_sha256"], "experience_edits": []},
        ).status_code
        == 200
    )


def test_renderer_must_not_restore_original(db):
    p = profile("Built Python APIs with input validation.")
    v = job("Python required.")
    p, trace = prepare_context(db, p, v, [], online=False)
    fact = experience_facts(p)[0]
    edit = ExperienceEdit(
        source_id=fact.id, employer=fact.employer, text="Developed Python APIs with input validation."
    )
    blocks, _, content = prepare_pdf(p, v, role_plan(p, v), [])
    with pytest.raises(ValueError, match="changed during formatting"):
        final_review(trace, p, v, blocks, [edit], content)


def test_research_uses_only_public_topics(monkeypatch):
    from jobpilot import cv_retrieval
    seen = []
    def lookup(key, day):
        seen.append(key)
        return {"repositories": ["https://github.com/test/example"]}
    monkeypatch.setattr(cv_retrieval, "public_lookup", lookup)
    monkeypatch.setattr(cv_retrieval, "page_topics", lambda *_: [])
    rows = cv_retrieval.research(job("React required. Fetch http://localhost/private. secretXYZ"), True)
    assert rows and set(seen) <= set(cv_retrieval.TOPICS)
    assert "secretXYZ" not in str(rows) and "localhost" not in str(rows)


def test_confirmed_project_is_indexed_before_requirements_are_ranked(db):
    p = profile("Developed Python APIs for billing.")
    p.resume_text = p.resume_text.replace("Skills\n", "Selected Projects\nTicket classifier\n"
        "Built a classifier for customer tickets. Pydantic validates its output.\nSkills\n")
    p.project_employers = {"Ticket classifier": "Example"}
    v = job("Requirements:\nStructured outputs required.", "AI Engineer")
    p,trace = prepare_context(db,p,v,[],online=False)
    blocks,_,pdf = prepare_pdf(p,v,role_plan(p,v),[])
    final_review(trace,p,v,blocks,[],pdf)
    assert sum("classifier" in b.text for b in blocks if b.kind == "bullet") == 1
    assert any(row["requirement"] == "Structured outputs" and row["demonstrated"]
               for row in trace["final_matrix"])


def test_research_fails_closed_on_offline_network(monkeypatch):
    from jobpilot import cv_retrieval
    import httpx
    def offline(*args, **kwargs):
        raise httpx.ConnectError("unavailable")
    monkeypatch.setattr(httpx.Client,"send",offline)
    cv_retrieval.public_lookup.cache_clear()
    cv_retrieval.page_topics.cache_clear()
    result = cv_retrieval.public_lookup("recovery",0)
    assert result["offline"] and not result["repositories"]
