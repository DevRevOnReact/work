from fastapi.testclient import TestClient
from sqlalchemy import select

from jobpilot.api import app
from jobpilot.config import settings
from jobpilot.cv_pdf import cv_document
from jobpilot.db import session
from jobpilot.domain import Profile
from jobpilot.models import Candidate
from jobpilot.resumes import activate_resume, verified_resume
from jobpilot.tailoring import ats_plan, resume_contexts
from test_tailoring import add_resume, job


def test_confirmation_is_sha_bound_audited_and_isolated_to_one_resume(db,tmp_path,monkeypatch):
    source="Jane Doe\nApplied AI Engineer\nExperience\nAcme | Engineer\n2023 - Present\n• Built Python APIs.\n" \
        "Earlier | Developer\n2020 - 2023\n• Built React forms.\nSelected Projects\nTicket classifier\n" \
        "Built a Python classifier with Pydantic validation of ambiguous requests.\nSkills\nPython Pydantic"
    ai=add_resume(db,tmp_path,source,"ai.txt",monkeypatch)
    front=add_resume(db,tmp_path,source,"frontend.txt",monkeypatch)
    db.get(Candidate,1).facts={"active_resume_id":front.id}
    db.commit()
    app.dependency_overrides[session]=lambda:db
    try:
        client=TestClient(app)
        body={"resume_sha256":ai.sha256,"project":"Ticket classifier","employer":"Acme"}
        path=f"/resumes/{ai.id}/project-employer"
        assert client.put(path,json={**body,"resume_sha256":"a"*64}).status_code==409
        assert client.put(path,json={**body,"employer":"Imaginary Company"}).status_code==422
        assert client.put(path,json={**body,"project":"Imaginary Project"}).status_code==422
        response=client.put(path,json=body)
        assert response.status_code==200,response.text
        contexts={r.id:p for r,p in resume_contexts(db,Profile())}
        assert contexts[front.id].project_employers=={}
        assert contexts[ai.id].project_employers=={"Ticket classifier":"Acme"}
        p=contexts[ai.id];v=job("Python Pydantic classifier validation required.")
        blocks,report=cv_document(p,v,ats_plan(p,v),[])
        text="\n".join(b.text for b in blocks)
        assert "Built a Python classifier" in text.split("Earlier | Developer")[0]
        assert "Ticket classifier" not in text and "Selected Projects" not in text
        assert report["project_placements"][0]["target"]=="Acme"
        candidate=db.get(Candidate,1)
        activate_resume(db,candidate,ai,verified_resume(db,ai,candidate.facts["resumes"]))
        assert candidate.facts["resumes"][ai.id]["project_employers"]=={"Ticket classifier":"Acme"}
        # Generic profile saves cannot inject/erase artifact-bound attribution.
        client.put("/profile",json={"project_employers":{"Ticket classifier":"Earlier"}})
        assert db.get(Candidate,1).facts["project_employers"]=={"Ticket classifier":"Acme"}
        monkeypatch.setattr(settings(),"auth_required",True)
        assert client.put(path,json=body).status_code==401
    finally:
        app.dependency_overrides.pop(session,None)


def test_confirmation_conflicting_with_explicit_source_employer_is_rejected(db,tmp_path,monkeypatch):
    source="Jane\nExperience\nAcme | Engineer\n2020 - Present\n• Built Python APIs.\n" \
        "Other | Developer\n2018 - 2020\n• Built Python reports.\nProjects\nReporting\nBuilt Python reporting at Acme."
    resume=add_resume(db,tmp_path,source,"resume.txt",monkeypatch);db.commit()
    app.dependency_overrides[session]=lambda:db
    try:
        response=TestClient(app).put(f"/resumes/{resume.id}/project-employer",json={
            "resume_sha256":resume.sha256,"project":"Reporting","employer":"Other"})
        assert response.status_code==422
    finally:
        app.dependency_overrides.pop(session,None)
