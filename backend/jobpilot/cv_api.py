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
from .cv_cache import experience_for
from .cv_experience import ExperienceEdit, validate_edits
from .cv_pdf import prepare_pdf
from .cv_role import declared_skills, role_plan
from .db import session
from .domain import Profile
from .models import Candidate
from .reply_assistant import AssistantError, DraftInput, choose_resume
from .tailoring import select_resume

routes = APIRouter()
PDF = "application/pdf"


class CVInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    vacancy_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    vacancy_url: str = Field(default="", max_length=2000)
    resume_id: UUID | None = None
    project_concept: ProjectConcept | None = None
    project_cases: list[ProjectConcept] | None = Field(default=None, max_length=2)
    experience_edits: list[ExperienceEdit] | None = Field(default=None, max_length=2)
    refresh_cases: bool = False


class CVDownloadInput(CVInput):
    document_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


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
        plan = role_plan(profile, vacancy)
        edits = body.experience_edits or []
        concept_note = ""
        cache_hit = False
        if body.experience_edits is None and generate_concept:
            edits, concept_note, cache_hit = experience_for(db, profile, vacancy, refresh=body.refresh_cases)
        validate_edits(edits, profile, vacancy, declared=declared_skills(vacancy))
        blocks, selection, content = prepare_pdf(profile, vacancy, plan, [edit.model_dump() for edit in edits])
    except (AssistantError, NeedsAttention, ValueError) as exc:
        raise HTTPException(422, str(exc)) from None
    name = re.sub(r"[^\w.-]+", "-", f"{vacancy.company}-{vacancy.title}", flags=re.UNICODE).strip("-.")[:100]
    return {**plan, "resume": {"id": resume.id, "filename": resume.filename, "reason": reason},
            "vacancy": {"title": vacancy.title, "company": vacancy.company},
            "filename": (name or "tailored-cv") + ".pdf", "document_sha256": hashlib.sha256(content).hexdigest(),
            "project_cases": [], "experience_edits": [edit.model_dump() for edit in edits], "selection": selection,
            "quality":selection["quality"],
            "case_cache_hit": cache_hit,
            "project_concept": None, "concept_note": "",
            "preview_text": "\n".join(block.text for block in blocks)}, content


@routes.post("/cv")
def preview_cv(body: CVInput, db: Session = Depends(session)) -> dict:
    report, _ = build_cv(body, db)
    return report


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
