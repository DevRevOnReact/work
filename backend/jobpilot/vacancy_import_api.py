"""Private, user-added vacancies. These never enter the auto-apply or alert queues."""
import asyncio
import hashlib
import json
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .db import session
from .domain import JobInput
from .http import authenticate
from .models import VacancyRecord, now
from .vacancy_import import Posting, fetch_posting, public_link

router = APIRouter(prefix="/vacancies", dependencies=[Depends(authenticate)])


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    url: str = Field(min_length=1, max_length=2000)
    posting: Posting | None = None
    refresh: bool = False


def linked_id(url: str) -> str:
    # Do not let edits overwrite the employer feed, scoring history or another source.
    return hashlib.sha256(("manual-link:" + url).encode()).hexdigest()


def card(key: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"vacancy_id": key, "canonical_url": data["canonical_url"],
            **Posting.model_validate({k: data[k] for k in Posting.model_fields}).model_dump()}


@router.get("/imported")
def recent(offset: int = Query(default=0, ge=0), db: Session = Depends(session)) -> list[dict[str, Any]]:
    v = VacancyRecord
    query = select(v.id.label("vacancy_id"), *(v.data[key].as_string().label(key) for key in
        ("canonical_url", "title", "company"))).where(v.data["imported_by_link"].as_boolean().is_(True))
    return [dict(row) for row in db.execute(query.order_by(v.last_seen.desc(), v.id).offset(offset).limit(10)).mappings()]


@router.post("/import")
def add_link(body: ImportRequest, db: Session = Depends(session)) -> dict[str, Any]:
    try:
        url = public_link(body.url)
    except ValueError:
        raise HTTPException(422, "Укажите публичную HTTPS-ссылку на вакансию.") from None
    key = linked_id(url)
    posting = body.posting
    if not posting:
        existing = db.get(VacancyRecord, key)
        if existing and not body.refresh:
            return card(key, existing.data)
        db.commit()  # Release the connection while waiting for a remote page.
        try:
            posting = asyncio.run(fetch_posting(url))
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {401, 403, 429}:
                raise HTTPException(424, "Сайт ограничил доступ. Вставьте текст вакансии вручную.") from None
            raise HTTPException(424, "Страница вакансии недоступна. Проверьте ссылку.") from None
        except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, LookupError, RecursionError, TypeError, AttributeError):
            raise HTTPException(424, "Не удалось прочитать страницу. Вставьте текст вакансии вручную.") from None
    stamp = now()
    data = JobInput(provider="manual", canonical_url=url, external_id=key, **posting.model_dump(),
                    verification_status="user_provided" if body.posting else "imported").model_dump(mode="json")
    data["imported_by_link"] = True
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    stmt = insert(VacancyRecord).values(id=key, data=data, content_hash=digest, first_seen=stamp, last_seen=stamp)
    if body.posting or body.refresh:
        db.execute(stmt.on_conflict_do_update(index_elements=[VacancyRecord.id],
                   set_={"data": data, "content_hash": digest, "last_seen": stamp}))
    else:
        db.execute(stmt.on_conflict_do_nothing(index_elements=[VacancyRecord.id]))
    db.commit()
    return card(key, db.execute(select(VacancyRecord.data).where(VacancyRecord.id == key)).scalar_one())
