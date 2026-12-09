"""On-demand vacancy CVs; no application, inference or active-profile mutation."""
import hashlib
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .answers import NeedsAttention
from .application_assistant import resolve_listing
from .db import session
from .domain import Profile
from .models import Candidate
from .reply_assistant import AssistantError, DraftInput, choose_resume
from .tailoring import ats_plan, generate_resume, resume_paragraphs, select_resume

routes = APIRouter()
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class CVInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    vacancy_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    vacancy_url: str = Field(default="", max_length=2000)
    resume_id: UUID | None = None


class CVDownloadInput(CVInput):
    document_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def build_cv(body: CVInput, db: Session) -> tuple[dict, bytes]:
    request = DraftInput(id=uuid4(), question="Prepare CV", mode="application",
                         **body.model_dump(include={"vacancy_id", "vacancy_url", "resume_id"}))
    try:
        vacancy = resolve_listing(db, request)
        if body.resume_id:
            resume, profile, reason = choose_resume(db, request, vacancy.title + "\n" + vacancy.description)
        else:
            candidate = db.get(Candidate, 1)
            resume, profile = select_resume(db, vacancy, Profile.model_validate(candidate.facts if candidate else {}))
            reason = "Подобрано по требованиям вакансии и подтверждённому опыту."
        plan = ats_plan(profile, vacancy)
        paragraphs = resume_paragraphs(resume, profile, vacancy)
        with TemporaryDirectory(prefix="jobpilot-cv-") as directory:
            content = generate_resume(resume, profile, vacancy, Path(directory)).read_bytes()
    except (AssistantError, NeedsAttention) as exc:
        raise HTTPException(422, str(exc)) from None
    name = re.sub(r"[^\w.-]+", "-", f"{vacancy.company}-{vacancy.title}", flags=re.UNICODE).strip("-.")[:100]
    return {**plan, "resume": {"id": resume.id, "filename": resume.filename, "reason": reason},
            "vacancy": {"title": vacancy.title, "company": vacancy.company},
            "filename": (name or "tailored-cv") + ".docx", "document_sha256": hashlib.sha256(content).hexdigest(),
            "preview_text": "\n".join(text for text, _ in paragraphs)}, content


@routes.post("/cv")
def preview_cv(body: CVInput, db: Session = Depends(session)) -> dict:
    report, _ = build_cv(body, db)
    return report


@routes.post("/cv/file")
def download_cv(body: CVDownloadInput, db: Session = Depends(session)) -> Response:
    report, content = reviewed_cv(body, db)
    return Response(content, media_type=DOCX, headers={"Cache-Control": "private, no-store",
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(report["filename"])})


def reviewed_cv(body: CVDownloadInput, db: Session) -> tuple[dict, bytes]:
    report, content = build_cv(body, db)
    if report["document_sha256"] != body.document_sha256:
        raise HTTPException(409, "Резюме или вакансия изменились. Создайте CV заново перед скачиванием.")
    return report, content
