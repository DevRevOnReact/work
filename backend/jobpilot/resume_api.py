import hashlib
from pathlib import Path
from typing import Any
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.responses import Response
from urllib.parse import quote
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import settings
from .cv_knowledge import EvidenceCard, records as evidence_records
from .domain import Profile
from .db import session
from .http import authenticate, serialize
from .models import (
    Application,
    Candidate,
    ResumeFile,
    SavedSearch,
    Resume,
    uid,
)
from .resumes import (
    MAX_UPLOAD_BYTES,
    MEDIA_TYPES,
    activate_resume,
    parse_resume,
    verified_resume,
)
from .search_setup import search_defaults
from .resume_storage import read_file, store_file
from .services import (
    audit,
)

router = APIRouter(dependencies=[Depends(authenticate)])


class EvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resume_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    version: int
    cards: list[EvidenceCard] = Field(max_length=60)


@router.get("/resumes/{resume_id}/experience")
def read_experience(resume_id: UUID, db: Session = Depends(session)) -> dict:
    resume = db.get(Resume, str(resume_id))
    candidate = db.get(Candidate, 1)
    if not resume or not resume.storage_key or not candidate:
        raise HTTPException(404, "Резюме не найдено")
    records = candidate.facts.get("resumes", {})
    try:
        parsed = verified_resume(db, resume, records)
    except (ValueError, OSError):
        raise HTTPException(422, "Не удалось проверить резюме") from None
    profile = Profile(active_resume_id=resume.id, resume_text=parsed.text)
    row = records.get(resume.id, {})
    return {"anchors": evidence_records(profile), "resume_sha256": resume.sha256, "version": candidate.version,
            "cards": row.get("experience_cards", []) if row.get("sha256") == resume.sha256 else []}


@router.put("/resumes/{resume_id}/experience")
def write_experience(resume_id: UUID, body: EvidenceInput, db: Session = Depends(session)) -> dict:
    candidate = db.scalar(select(Candidate).where(Candidate.id == 1).with_for_update())
    if not candidate:
        raise HTTPException(404, "Профиль не найден")
    current = read_experience(resume_id, db)
    if body.version != candidate.version or body.resume_sha256 != current["resume_sha256"]:
        raise HTTPException(409, "Обновите данные профиля перед сохранением")
    allowed = {r["id"] for r in current["anchors"]}
    if any(card.anchor not in allowed for card in body.cards):
        raise HTTPException(422, "Запись относится к другому резюме")
    records = dict(candidate.facts.get("resumes", {}))
    key = str(resume_id)
    records[key] = {**records.get(key, {}), "sha256": body.resume_sha256,
                    "experience_cards": [c.model_dump() for c in body.cards]}
    candidate.facts = {**candidate.facts, "resumes": records}
    candidate.version += 1
    audit(db, "resume_experience_updated", {"resume_id": key, "count": len(body.cards)})
    db.commit()
    return {"version": candidate.version, "count": len(body.cards)}


class ProjectEmployerInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    resume_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    project: str = Field(min_length=1, max_length=250)
    employer: str = Field(min_length=1, max_length=250)


@router.put("/resumes/{resume_id}/project-employer")
def confirm_project_employer(resume_id: UUID, body: ProjectEmployerInput, db: Session = Depends(session)) -> dict:
    from .answers import NeedsAttention
    from .cv_pdf import HEADINGS, employer_name, experience_groups, integrate_projects, section_blocks
    resume = db.get(Resume, str(resume_id))
    candidate = db.scalar(select(Candidate).where(Candidate.id == 1).with_for_update())
    if not resume or not resume.storage_key or not candidate:
        raise HTTPException(404, "Резюме не найдено")
    if body.resume_sha256 != resume.sha256:
        raise HTTPException(409, "Исходное резюме изменилось. Подтвердите проект заново.")
    records = dict(candidate.facts.get("resumes", {}))
    try:
        parsed = verified_resume(db, resume, records)
    except (ValueError, OSError):
        raise HTTPException(422, "Не удалось проверить исходный файл резюме") from None
    sections: dict[str,list[str]] = {"Experience":[],"Selected Projects":[]}
    current = ""
    for raw in parsed.text.splitlines():
        line = raw.strip()
        if line.rstrip(":").casefold() in HEADINGS:
            current = HEADINGS[line.rstrip(":").casefold()]
        elif line and current in sections:
            sections[current].append(line)
    employers = [employer_name(group) for group in experience_groups(section_blocks("Experience",sections["Experience"]))]
    projects = [block.text for block in section_blocks("Selected Projects",sections["Selected Projects"]) if block.kind=="subheading"]
    if body.project not in projects or body.employer not in employers:
        raise HTTPException(422, "Проект и компания должны присутствовать в выбранном исходном резюме")
    try:
        integrate_projects({name:section_blocks(name,lines) for name,lines in sections.items()}, {body.project:body.employer})
    except NeedsAttention as exc:
        raise HTTPException(422,str(exc)) from None
    previous = records.get(resume.id, {})
    owners = dict(previous.get("project_employers", {})) if previous.get("sha256") == resume.sha256 else {}
    owners[body.project] = body.employer
    records[resume.id] = {**previous,"sha256":resume.sha256,"project_employers":owners}
    candidate.facts = {**candidate.facts,"resumes":records}
    if candidate.facts.get("active_resume_id") == resume.id:
        candidate.facts = {**candidate.facts,"project_employers":owners}
    candidate.version += 1
    audit(db,"resume_project_employer_confirmed",{"resume_id":resume.id,"sha256":resume.sha256,
          "project":body.project,"employer":body.employer,"profile_version":candidate.version})
    db.commit()
    return {"resume_id":resume.id,"resume_sha256":resume.sha256,"project_employers":owners}


@router.get("/resumes")
def resumes(db: Session = Depends(session)) -> list[dict[str, Any]]:
    candidate = db.get(Candidate, 1)
    facts = candidate.facts if candidate else {}
    records = facts.get("resumes", {})
    return [
        {
            "search_defaults": search_defaults(r, records.get(r.id, {})),
            **serialize(r), "active": facts.get("active_resume_id") == r.id,
            "parse_warnings": records.get(r.id, {}).get("warnings", []),
            "text_length": len(records.get(r.id, {}).get("text", "")),
        }
        for r in db.scalars(select(Resume).where(Resume.storage_key != "").order_by(Resume.created_at.desc()))
    ]


@router.post("/resumes")
async def upload_resume(
    variant: str = Form(default="general"), file: UploadFile = File(), db: Session = Depends(session)
) -> dict[str, Any]:
    if variant not in {"general", "frontend", "full-stack", "react-python-ai"}:
        raise HTTPException(422, "Неизвестный вариант резюме")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    filename = Path((file.filename or "resume.pdf").replace("\\", "/")).name
    if len(filename) > 255:
        raise HTTPException(422, "Имя файла резюме должно содержать не более 255 символов")
    digest = hashlib.sha256(content).hexdigest()
    # Serialize uploads and deletes per workspace, including simultaneous requests.
    candidate = db.scalar(select(Candidate).where(Candidate.id == 1).with_for_update())
    if candidate is None:
        raise HTTPException(409, "Профиль кандидата отсутствует")
    existing = db.scalar(select(Resume.filename).where(
        Resume.sha256 == digest, Resume.storage_key != ""
    ).order_by(Resume.created_at).limit(1))
    if existing is not None:
        raise HTTPException(409, f"Этот файл уже загружен как «{existing}». Новый поиск не создан.")
    try:
        parsed = parse_resume(content, filename)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    key = uid() + Path(filename).suffix.lower()
    folder = settings().data_dir / "resumes"
    resume = Resume(
        variant=variant,
        filename=filename,
        storage_key=key,
        sha256=digest,
    )
    path = folder / key
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        db.add(resume)
        db.flush()
        store_file(db, resume, content)
        audit(db, "cv_uploaded", {"resume_id": resume.id, "variant": variant, "sha256": resume.sha256})
        count = activate_resume(db, candidate, resume, parsed)
        from .search_setup import ensure_resume_searches
        ensure_resume_searches(db)
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    return {
        **serialize(resume), "active": True, "parsed_facts": parsed.facts,
        "parse_warnings": parsed.warnings, "text_length": len(parsed.text), "jobs_rescored": count,
    }


@router.post("/resumes/{resume_id}/activate")
def activate_uploaded_resume(resume_id: str, db: Session = Depends(session)) -> dict[str, Any]:
    candidate = db.scalar(select(Candidate).where(Candidate.id == 1).with_for_update())
    resume = db.get(Resume, resume_id)
    if resume is None or not resume.storage_key:
        raise HTTPException(404, "Резюме не найдено")
    if candidate is None:
        raise HTTPException(409, "Профиль кандидата отсутствует")
    try:
        parsed = verified_resume(db, resume, candidate.facts.get("resumes", {}))
    except OSError as exc:
        raise HTTPException(409, "Файл резюме недоступен. Загрузите его повторно") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    count = activate_resume(db, candidate, resume, parsed)
    db.commit()
    return {
        **serialize(resume), "active": True, "parsed_facts": parsed.facts,
        "parse_warnings": parsed.warnings, "text_length": len(parsed.text), "jobs_rescored": count,
    }


@router.get("/resumes/{resume_id}/file")
def resume_file(resume_id: str, db: Session = Depends(session)) -> Response:
    r = db.get(Resume, resume_id)
    if not r or not r.storage_key:
        raise HTTPException(404, "Резюме не найдено")
    if settings().store_resume_files_in_db:
        try:
            content = read_file(db, r)
        except (OSError, ValueError) as exc:
            raise HTTPException(404, "Файл резюме недоступен") from exc
        return Response(content, media_type=MEDIA_TYPES.get(Path(r.filename).suffix.lower(), "application/octet-stream"),
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(r.filename)}"})
    path = settings().data_dir / "resumes" / r.storage_key
    if not path.is_file():
        raise HTTPException(404, "Файл резюме недоступен")
    return FileResponse(
        path, filename=r.filename,
        media_type=MEDIA_TYPES.get(Path(r.filename).suffix.lower(), "application/octet-stream"),
    )




@router.delete("/resumes/{resume_id}")
def delete_resume(resume_id: str, db: Session = Depends(session)) -> dict[str, Any]:
    from .automation import ACTIVE_STATES, WAIT_STATES
    from .resumes import rescore_pending
    from .search_api import archive_search

    candidate = db.scalar(select(Candidate).where(Candidate.id == 1).with_for_update())
    resume = db.scalar(select(Resume).where(Resume.id == resume_id).with_for_update())
    if not candidate or not resume or not resume.storage_key:
        raise HTTPException(404, "Резюме не найдено")
    searches = list(db.scalars(select(SavedSearch).where(SavedSearch.resume_id == resume_id).with_for_update()))
    if any(s.status in {"queued", "running"} for s in searches):
        raise HTTPException(409, "Дождитесь завершения поиска по этому резюме")
    blocked = ACTIVE_STATES | WAIT_STATES | {"READY", "APPLYING", "SUBMITTING", "SUBMISSION_UNCERTAIN"}
    if db.scalar(select(Application.id).where(Application.resume_id == resume_id,
                                              Application.state.in_(blocked)).limit(1)):
        raise HTTPException(409, "Резюме используется в отклике. Завершите или отмените отклик.")
    for search in searches:
        archive_search(db, search)

    records = dict(candidate.facts.get("resumes", {}))
    records.pop(resume_id, None)
    facts = {**candidate.facts, "resumes": records}
    active = facts.get("active_resume_id") == resume_id
    if active:
        defaults = Profile().model_dump()
        for field in ("active_resume_id", "resume_filename", "resume_text", "resume_parse_warnings",
                      "skills", "domains", "employment", "projects", "education", "languages",
                      "years_experience", "evidence", "resume_links", "project_employers"):
            facts[field] = defaults[field]
        for other in db.scalars(select(Resume).where(Resume.id != resume_id, Resume.storage_key != "")
                                .order_by(Resume.created_at.desc(), Resume.id)):
            record = records.get(other.id, {})
            if not record.get("text") or record.get("search_retired"):
                continue
            try:
                parsed = verified_resume(db, other, records)
            except (OSError, ValueError):
                continue
            for field in ("skills", "domains", "employment", "projects", "education", "languages",
                          "years_experience", "resume_links"):
                facts[field] = parsed.facts.get(field, defaults[field])
            facts.update(active_resume_id=other.id, resume_filename=other.filename, resume_text=parsed.text,
                         resume_parse_warnings=parsed.warnings, project_employers=record.get("project_employers", {}))
            break
    candidate.facts = facts
    candidate.version += 1
    path = settings().data_dir / "resumes" / resume.storage_key
    db.execute(delete(ResumeFile).where(ResumeFile.resume_id == resume_id))
    # Historical searches and submitted applications retain their foreign keys.
    resume.storage_key = ""
    if active:
        rescore_pending(db)
    audit(db, "cv_deleted", {"resume_id": resume_id, "searches": len(searches)})
    db.commit()
    if path.parent == settings().data_dir / "resumes":
        path.unlink(missing_ok=True)
    return {"deleted": True, "active_resume_id": facts.get("active_resume_id")}
