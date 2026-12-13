"""Provenance boundaries for three independent CV directions and model failures."""
import json
from datetime import timedelta

import httpx
import pytest

from jobpilot import cv_cache, cv_experience
from jobpilot.config import settings
from jobpilot.cv_experience import ExperienceEdit, experience_facts, selected_facts, validate_edits
from jobpilot.cv_pdf import cv_document
from jobpilot.domain import Profile
from jobpilot.models import CVCaseCache, now
from jobpilot.tailoring import ats_plan
from test_tailoring import job


def profile(direction="frontend"):
    text = {"frontend": "Reduced React dashboard API requests by 28% using TanStack Query caching.",
            "fullstack": "Built Python reporting APIs using PostgreSQL with role-based access.",
            "applied_ai": "Built LLM-assisted imports with operator review of ambiguous document mappings."}[direction]
    return Profile(active_resume_id={"frontend":"a", "fullstack":"b", "applied_ai":"c"}[direction],
        search_direction=direction, resume_text=f"Jane Doe\nExperience\nAcme | Software Engineer\n2023 - Present\n• {text}\n"
        "Earlier | Developer\n2020 - 2023\n• Built React and Python reporting interfaces.\nSkills\nReact Python PostgreSQL")


def edit_for(p, text=None):
    f = experience_facts(p)[0]
    return ExperienceEdit(source_id=f.id, employer=f.employer, text=text or f.text)


@pytest.mark.parametrize("direction", ["frontend", "fullstack", "applied_ai"])
def test_variant_ids_and_company_attribution_cannot_cross(direction):
    p = profile(direction);e = edit_for(p)
    validate_edits([e],p,job())
    for other in {"frontend", "fullstack", "applied_ai"} - {direction}:
        with pytest.raises(ValueError,match="attribution"):
            validate_edits([e],profile(other),job())
    with pytest.raises(ValueError,match="attribution"):
        validate_edits([e.model_copy(update={"employer":"Earlier | Developer"})],p,job())
    assert cv_experience.direction_for(p) == direction


def test_pdf_soft_wraps_keep_source_id_and_exact_employer():
    p = profile().model_copy(update={"resume_text": "Jane\nWork Experience\nAcme | Engineer\nSep 2023 - Present\n"
        "• Built React forms.\nKept settings through checkout.\n• Reduced API requests by 28%.\nEducation\nSchool 2020"})
    facts=experience_facts(p)
    assert len(facts)==2 and facts[0].text=="Built React forms. Kept settings through checkout."
    assert all(f.employer=="Acme | Engineer" for f in facts)
    assert experience_facts(p)==facts
    assert experience_facts(p.model_copy(update={"active_resume_id":"different"}))[0].id!=facts[0].id


@pytest.mark.parametrize("text", [
    "Reduced React dashboard API requests by 80% using TanStack Query caching.",
    "Reduced React dashboard API requests by 28s using TanStack Query caching.",
    "Reduced React dashboard API requests by 28 users using TanStack Query caching.",
    "Reduced React dashboard API requests by 28% using Axios and TanStack Query caching.",
    "Reduced React dashboard API requests by 28% using Redis and TanStack Query caching.",
    "Maybe reduced React dashboard API requests by 28% using TanStack Query caching.",
    "Led React dashboard API requests reduction by 28% using TanStack Query caching.",
    "Increased React dashboard API requests by 28% using TanStack Query caching.",
    "Reduced Google React dashboard API requests by 28% using TanStack Query caching.",
])
def test_new_metrics_tools_hedging_leadership_and_target_employer_are_rejected(text):
    p=profile()
    with pytest.raises(ValueError):
        validate_edits([edit_for(p,text)],p,job().model_copy(update={"company":"Google"}))


def test_rewrites_replace_source_bullet_without_new_sections():
    p=profile();vacancy=job("React TanStack Query caching and reporting interfaces required.","Frontend Engineer")
    edits=[edit_for(p,"Reduced React dashboard API requests by 28% through TanStack Query caching.")]
    blocks,report=cv_document(p,vacancy,ats_plan(p,vacancy),[e.model_dump() for e in edits])
    text="\n".join(b.text for b in blocks)
    assert edits[0].text in text.split("Earlier | Developer")[0]
    assert all(h not in text for h in ["Selected Projects","Delivery approach","Additional experience"])
    assert report["experience_edits"]==1
    facts=selected_facts(p,vacancy)
    assert len(facts)==2 and len({f.employer for f in facts})==2


def test_model_uses_only_selected_direction_and_source_facts(monkeypatch):
    monkeypatch.setattr(settings(),"assistant_model_url","http://model.invalid")
    for direction in ["frontend","fullstack","applied_ai"]:
        p=profile(direction)
        def respond(url,**kwargs):
            payload=json.loads(kwargs["json"]["messages"][1]["content"])
            assert payload["direction"]==direction
            assert kwargs["json"]["options"]["num_predict"]==550
            assert payload["fictional_style_example_only"]["fictional"] is True
            return httpx.Response(200,request=httpx.Request("POST",url),json={"message":{"content":json.dumps(
                {f["output_key"]:f["text"] for f in payload["source_facts"]})}})
        monkeypatch.setattr(httpx,"post",respond)
        edits,note=cv_experience.suggest_experience(p,job("React Python LLM reporting APIs required."))
        assert edits and not note


def test_cache_revalidates_source_and_expires_failed_rewrite(db,monkeypatch):
    p=profile();v=job("React API caching required.")
    calls=[]
    monkeypatch.setattr(cv_cache,"suggest_experience",lambda *a:(calls.append(1) or [edit_for(a[0])],""))
    assert cv_cache.experience_for(db,p,v)[2] is False
    assert cv_cache.experience_for(db,p,v)[2] is True and len(calls)==1
    cv_cache.experience_for(db,profile("fullstack"),v)
    assert len(calls)==2
    row=db.get(CVCaseCache,cv_cache.experience_key(p,v))
    row.projects=[edit_for(p).model_copy(update={"employer":"Other employer"}).model_dump()];db.commit()
    assert cv_cache.experience_for(db,p,v)[2] is False and len(calls)==3
    row.expires_at=now()-timedelta(seconds=1);db.commit()
    cv_cache.experience_for(db,p,v)
    assert len(calls)==4
    monkeypatch.setattr(cv_cache,"suggest_experience",lambda *a:([],"Validation failed"))
    assert cv_cache.experience_for(db,p,v,refresh=True)==([],"Validation failed",False)
    assert cv_cache.experience_for(db,p,v)==([],"Validation failed",False)


def test_only_rejected_achievement_is_repaired_without_changing_accepted_text(monkeypatch):
    monkeypatch.setattr(settings(),"assistant_model_url","http://model.invalid")
    calls=[]
    def respond(url,**kwargs):
        payload=json.loads(kwargs["json"]["messages"][1]["content"])
        calls.append(payload)
        facts=payload["source_facts"]
        if len(calls)==2:
            assert len(facts)==1 and payload["previous_validation_errors"]
        rewrites={f["output_key"]:f["text"] for f in facts}
        if len(calls)==1:
            rewrites[facts[0]["output_key"]]="Invented a new system at Google."
        return httpx.Response(200,request=httpx.Request("POST",url),json={"message":{"content":json.dumps(rewrites)}})
    monkeypatch.setattr(httpx,"post",respond)
    edits,note=cv_experience.suggest_experience(profile(),job("React dashboard API requests required."))
    assert len(edits)==2 and not note and len(calls)==2
    assert edits[1].text==calls[0]["source_facts"][1]["text"]


def test_repair_shares_deadline_and_preserves_valid_achievement_if_budget_exhausted(monkeypatch):
    monkeypatch.setattr(settings(),"assistant_model_url","http://model.invalid")
    times=iter([0.,1.,114.]);monkeypatch.setattr(cv_experience,"monotonic",lambda:next(times))
    calls=[]
    def respond(url,**kwargs):
        calls.append(1)
        facts=json.loads(kwargs["json"]["messages"][1]["content"])["source_facts"]
        rewrites={f["output_key"]:f["text"] for f in facts}
        rewrites[facts[0]["output_key"]]="Invented a new system at Google."
        return httpx.Response(200,request=httpx.Request("POST",url),json={"message":{"content":json.dumps(rewrites)}})
    monkeypatch.setattr(httpx,"post",respond)
    edits,note=cv_experience.suggest_experience(profile(),job("React dashboard API requests required."))
    assert len(edits)==1 and note and len(calls)==1


def test_supported_multiword_technology_alias_is_not_a_new_product_name():
    p=profile().model_copy(update={"resume_text":profile().resume_text.replace("TanStack Query","React Query")})
    validate_edits([edit_for(p,"Reduced React dashboard API requests by 28% using TanStack Query caching.")],p,job())


def test_model_timeout_does_not_queue_second_inference(monkeypatch):
    monkeypatch.setattr(settings(),"assistant_model_url","http://model.invalid")
    calls=[]
    def offline(url,**kwargs):
        calls.append(1)
        raise httpx.ReadTimeout("Timed out",request=httpx.Request("POST",url))
    monkeypatch.setattr(httpx,"post",offline)
    edits,note=cv_experience.suggest_experience(profile(),job("React dashboard API requests required."))
    assert not edits and note and len(calls)==1


def test_model_only_rewrites_details_that_survive_vacancy_selection():
    p = Profile(resume_text="Jane\nExperience\nAcme | Developer\n2023 - Present\n"
                "• Built React forms with TypeScript.\n• Maintained office spreadsheets.\nSkills\nReact")
    vacancy = job("React and TypeScript forms required.", "Frontend Developer")
    facts = selected_facts(p, vacancy)
    assert len(facts) == 1 and "React" in facts[0].text


@pytest.mark.parametrize("tail", [
    " Reduced costs by 75%.",
    " Styled components using Axios.",
    " You will maintain React components.",
    " Built payment interfaces supporting international customers across multiple languages and time zones.",
])
def test_owner_skills_do_not_authorize_job_quotes_invalid_implementations_or_new_metrics(tail):
    p = profile()
    vacancy = job("React and Axios required." + tail)
    edit = edit_for(p, experience_facts(p)[0].text + tail)
    with pytest.raises(ValueError):
        validate_edits([edit], p, vacancy, declared={"React","Axios"})

