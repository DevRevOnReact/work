"""Vacancy-focused PDF CVs with employer-scoped, source-validated achievements."""
import hashlib
import re
from uuid import UUID, uuid4
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .answers import NeedsAttention
from .application_assistant import resolve_listing
from .cv_concepts import ProjectConcept
from .cv_cache import cached, experience_for
from .cv_experience import ExperienceEdit, validate_edits
from .cv_pdf import Block, prepare_pdf, render_pdf
from .cv_chat import propose
from .cv_role import declared_skills, role_plan
from .db import session
from .domain import Profile
from .models import Candidate
from .reply_assistant import AssistantError, DraftInput, choose_resume
from .tailoring import resume_contexts, select_resume
from .cv_pipeline import VERSION, prepare_context, final_review, save_trace
from .config import settings
from . import cv_synthesizer as synth

routes = APIRouter()
PDF = "application/pdf"


class CVInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    vacancy_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    vacancy_url: str = Field(default="", max_length=2000)
    resume_id: UUID | None = None
    project_concept: ProjectConcept | None = None
    project_cases: list[ProjectConcept] | None = Field(default=None, max_length=2)
    experience_edits: list[ExperienceEdit] | None = Field(default=None, max_length=4)
    refresh_cases: bool = False
    auto_cases: bool = False
    huihui_only: bool = False
    base_only: bool = False
    variation: int = Field(default=0,ge=0)


class CVDownloadInput(CVInput):
    document_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    case_snapshot: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")


class CVChatInput(CVDownloadInput):
    instruction: str = Field(min_length=1, max_length=1200)
    case_snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")


def build_cv(body: CVInput, db: Session, *, generate_concept: bool = True) -> tuple[dict, bytes]:
    if body.project_cases or body.project_concept:
        raise HTTPException(409, "Формат CV обновлён. Создайте CV заново для адаптации опыта по компаниям.")
    request = DraftInput(id=uuid4(), question="Prepare CV", mode="application",
                         **body.model_dump(include={"vacancy_id", "vacancy_url", "resume_id"}))
    try:
        vacancy = resolve_listing(db, request)
        if body.resume_id:
            resume, profile, reason = choose_resume(db, request, vacancy.title + "\n" + vacancy.description)
        else:
            candidate = db.get(Candidate, 1)
            resume, profile = select_resume(db, vacancy, Profile.model_validate(candidate.facts if candidate else {}))
            reason = "Подобрано подходящее направление резюме."
        resume_only = body.huihui_only or body.base_only
        contexts = [] if resume_only else resume_contexts(db, profile)
        original = profile
        profile, trace = prepare_context(db, profile, vacancy, contexts, resume_only=resume_only,
            online=bool(not resume_only and generate_concept and body.experience_edits is None and settings().cv_public_research
                        and settings().assistant_model_url))
        plan = role_plan(profile, vacancy)
        edits = body.experience_edits or []
        concept_note = ""
        cache_hit = False
        if not resume_only and body.experience_edits is None and generate_concept:
            edits, concept_note, cache_hit = experience_for(db, profile, vacancy, refresh=body.refresh_cases,
                                                           attempts=trace.setdefault("attempts", []))
        validate_edits(edits, profile, vacancy, declared=declared_skills(vacancy))
        blocks, selection, content = prepare_pdf(profile, vacancy, plan, [edit.model_dump() for edit in edits])
        final_review(trace, profile, vacancy, blocks, edits, content)
        required = trace["mandatory_coverage"]["requirements"]
        if required:
            demonstrated = trace["mandatory_coverage"]["covered"]
            quality = selection["quality"]
            quality["demonstrated_required"] = demonstrated
            practice = next(r for r in quality["criteria"] if r["key"] == "practice")
            practice["score"] = round(10 * demonstrated / len(required), 1)
            practice["details"] = (f"Реализация в Experience с привязкой к источнику: "
                                   f"{demonstrated}/{len(required)} обязательных задач.")
            quality["minimum"] = min(r["score"] for r in quality["criteria"])
        trace.update(selection=selection, cache_hit=cache_hit, generation_note=concept_note)
        gaps = []
        anchors = []
        instant_cases: list[dict] = []
        if not resume_only and generate_concept and settings().assistant_model_url:
            owner = db.get(Candidate, 1)
            saved = owner.facts.get("resumes", {}).get(resume.id, {}) if owner else {}
            cards = saved.get("experience_cards", []) if saved.get("sha256") == resume.sha256 else []
            ctx = synth.context(original, resume, trace, cards)
            if ctx["projects"] and ctx["gaps"]:
                from .cv_alternatives import instant
                instant_cases = instant(ctx)
                trace["synthesis"] = ctx
                gaps = [t["skill"] for t in ctx["gaps"]]
                anchors = [{k:p[k] for k in ("id", "employer", "period", "text")}
                           for p in ctx["projects"] if not p["project"]]
        chat: dict = {}
        saved_run: dict = {}
        used: list[dict] = []
        if body.auto_cases or resume_only:
            from .cv_assembly import assemble, proposals
            from io import BytesIO
            from pypdf import PdfReader
            if isinstance(body,CVDownloadInput) and (body.case_snapshot or body.auto_cases):
                snapshot = cached(db,body.case_snapshot) if body.case_snapshot else None
                saved_run = snapshot.projects[0] if snapshot and snapshot.note==VERSION else {}
                if (saved_run.get("base_digest")!=hashlib.sha256(content).hexdigest()
                        or saved_run.get("resume_sha")!=resume.sha256
                        or saved_run.get("requirements")!=trace["requirements"]):
                    raise HTTPException(409,"Версия CV устарела. Создайте CV заново.")
                items = saved_run["auto_cases"]
            elif isinstance(body,CVDownloadInput) or body.base_only:
                items=[]
            elif body.huihui_only:
                from .cv_direct import generate
                db.commit()
                ctx = synth.context(original,resume,trace,[])
                ctx["variation"] = body.variation
                if body.refresh_cases:
                    ctx["draft_id"] = request.id.hex
                items=generate(vacancy,trace["requirements"],blocks,ctx)
            elif body.refresh_cases:
                # Both ranked alternatives and per-skill proposals belong to earlier runs.
                items = instant_cases
            else:
                items = proposals(db,trace["synthesis"],instant_cases) if trace.get("synthesis") else []
            trace.update(base_digest=hashlib.sha256(content).hexdigest(),resume_sha=resume.sha256)
            blocks,content,used=assemble(blocks,content,items)
            trace["auto_cases"]=used
            patches = dict(saved_run.get("chat_patches", {}))
            history = list(saved_run.get("chat_history", []))
            if patches:
                for index, text in patches.items():
                    blocks[int(index)] = Block(blocks[int(index)].kind, text)
                content = render_pdf(blocks, compact=True)
            if isinstance(body, CVChatInput):
                if hashlib.sha256(content).hexdigest() != body.document_sha256:
                    raise HTTPException(409, "Версия CV изменилась. Откройте актуальную версию.")
                db.commit()
                reply = propose(blocks, body.instruction, vacancy.title, history)
                chat = {"message": reply.message, "changes": [
                    {"before": blocks[c.index].text, "after": c.text} for c in reply.changes]}
                for change in reply.changes:
                    patches[str(change.index)] = change.text
                    blocks[change.index] = Block(blocks[change.index].kind, change.text)
                history.append({"request": body.instruction, "answer": reply.message})
                trace.update(chat_patches=patches, chat_history=history[-3:])
                if reply.changes:
                    content = render_pdf(blocks, compact=True)
            if patches:
                final_review(trace, profile, vacancy, blocks, edits, content)
            if used or patches:
                selection["quality"]["pages"]=len(PdfReader(BytesIO(content)).pages)
                selection["words"]=sum(len(b.text.split()) for b in blocks)
                trace["validation"].update(pages=selection["quality"]["pages"],sha256=hashlib.sha256(content).hexdigest())
        if body.base_only:
            plan["warnings"] = [*plan.get("warnings", []), "CV собрано из резюме без генерации новых примеров опыта."]
        elif body.huihui_only and not used:
            plan["warnings"]=[*plan.get("warnings",[]),"Нет новых кейсов для размещения в Experience. Сохранён исходный опыт."]
        run_id = save_trace(db, trace) if generate_concept or chat else ""
    except (AssistantError, NeedsAttention, ValueError) as exc:
        raise HTTPException(422, str(exc)) from None
    name = re.sub(r"[^\w.-]+", "-", f"{vacancy.company}-{vacancy.title}", flags=re.UNICODE).strip("-.")[:100]
    if resume_only:
        name = f"{name or 'tailored-cv'}-{hashlib.sha256(content).hexdigest()[:8]}"
    return {**plan, **({"chat": chat} if chat else {}), "resume": {"id": resume.id, "filename": resume.filename, "reason": reason},
            "vacancy": {"title": vacancy.title, "company": vacancy.company},
            "filename": (name or "tailored-cv") + ".pdf", "document_sha256": hashlib.sha256(content).hexdigest(),
            "auto_count":len(used), "project_cases": [], "experience_edits": [edit.model_dump() for edit in edits], "selection": selection,
            "quality":selection["quality"],
            "pipeline":{"id":run_id, "requirements":trace["requirements"], "matrix":trace["final_matrix"],
                        "mandatory_coverage":trace["mandatory_coverage"],
                        "retrieval":trace["retrieval"], "gaps": gaps, "anchors": anchors,
                        "compare":settings().cv_compare_models, "instant":instant_cases,
                        "cases":[{"employer":c["employer"],"project":c["project"],"text":c["final_text"],
                                  "sources":[s["text"] for s in c["parts"]]}
                                 for c in trace["case_plans"] if c["included"]],
                        "review":trace["review"], "retrieved":len(trace["retrieved"]),
                        "validation":trace["validation"], "generation_note":concept_note},
            "case_cache_hit": cache_hit,
            "project_concept": None, "concept_note": "",
            "preview_text": "\n".join(block.text for block in blocks)}, content


@routes.post("/cv")
def preview_cv(body: CVInput, response: Response, db: Session = Depends(session)) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    report, _ = build_cv(body, db)
    return report


@routes.post("/cv/chat")
def chat_cv(body: CVChatInput, response: Response, db: Session = Depends(session)) -> dict:
    if not body.huihui_only or body.experience_edits:
        raise HTTPException(422, "Откройте CV, созданное через Huihui.")
    response.headers["Cache-Control"] = "private, no-store"
    report, _ = build_cv(body, db, generate_concept=False)
    return report


@routes.post("/cv/synthesis")
def synthesize(body: synth.SynthesisRequest, db: Session = Depends(session)) -> dict:
    return synth.advance(db, body)


@routes.post("/cv/synthesis/confirm")
def confirm_synthesis(body: synth.Approval, db: Session = Depends(session)) -> dict:
    return synth.confirm(db, body)


@routes.get("/cv/runs/{run_id}")
def review_run(run_id: str, db: Session = Depends(session)) -> Response:
    from fastapi.responses import JSONResponse
    row = cached(db, run_id) if re.fullmatch("[a-f0-9]{64}",run_id) else None
    if not row or row.note != VERSION or not row.projects:
        raise HTTPException(404, "Отчёт не найден или истёк срок хранения")
    return JSONResponse(row.projects[0], headers={"Cache-Control":"private, no-store"})


@routes.post("/cv/file")
def download_cv(body: CVDownloadInput, db: Session = Depends(session)) -> Response:
    report, content = reviewed_cv(body, db)
    return Response(content, media_type=PDF, headers={"Cache-Control": "private, no-store",
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(report["filename"])})


def reviewed_cv(body: CVDownloadInput, db: Session) -> tuple[dict, bytes]:
    # Download the reviewed achievements exactly; never run stochastic inference twice.
    report, content = build_cv(body, db, generate_concept=False)
    if report["document_sha256"] != body.document_sha256:
        raise HTTPException(409, "Резюме или вакансия изменились. Создайте CV заново перед скачиванием.")
    return report, content
