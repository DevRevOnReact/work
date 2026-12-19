"""Web sessions are resolved before opening any workspace database session."""

import hashlib
import hmac
import os
import re
import secrets
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from threading import BoundedSemaphore, Lock
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, SecretStr
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import settings, workspace, workspace_id
from .db import engine
from .http import authenticate
from .workspaces import migrate

router = APIRouter(dependencies=[Depends(authenticate)])
_attempts: deque[tuple[float, str]] = deque()
_lock = Lock()
_slots = BoundedSemaphore(3)


def owner() -> str:
    return os.getenv("LOGIN_USER") or "jobpilot"


def configured() -> None:
    if (
        not settings().auth_required
        or engine.dialect.name != "postgresql"
        or len(os.getenv("LOGIN_PASSWORD", "")) < 16
    ):
        raise HTTPException(503, "Для аккаунтов нужны PostgreSQL и защищённый вход")


def require_owner() -> None:
    if workspace_id.get():
        raise HTTPException(403, "Доступ только для суперадмина")


admin = APIRouter(prefix="/admin/accounts", dependencies=[Depends(require_owner), Depends(configured)])


def digest(token: str) -> str:
    return hmac.digest(os.environ["LOGIN_PASSWORD"].encode(), token.encode(), "sha256").hex()


def resolve(token: str) -> str:
    configured()
    with engine.connect() as conn:
        key = conn.scalar(
            text("""
            SELECT s.account FROM web_sessions s LEFT JOIN workspace_members m ON m.id=s.account
            WHERE s.digest=:digest AND s.expires > now() AND (s.account='' OR m.enabled)
        """),
            {"digest": digest(token)},
        )
    if key is None:
        raise HTTPException(401, "Войдите снова")
    if key and not settings().embedded_searches:
        raise HTTPException(503, "Для аккаунтов нужен встроенный планировщик")
    return str(key)


class WebSession:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = Headers(scope=scope) if scope["type"] == "http" else None
        if headers is None or "x-jobpilot-session" not in headers:
            # Internal bearer clients retain the original owner workspace.
            await self.app(scope, receive, send)
            return
        try:
            authenticate(headers.get("authorization", ""))
            key = await run_in_threadpool(resolve, headers["x-jobpilot-session"])
        except HTTPException as exc:
            await JSONResponse({"detail": exc.detail}, status_code=exc.status_code)(scope, receive, send)
            return
        with workspace(key):
            await self.app(scope, receive, send)


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    derived = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024
    )
    return salt + ":" + derived.hex()


def new_hash(secret: SecretStr | None) -> str:
    password = secret.get_secret_value() if secret else ""
    if len(password.strip()) < 12 or len(password) > 256:
        raise HTTPException(400, "Пароль должен содержать от 12 до 256 символов")
    return password_hash(password)


@contextmanager
def limit_attempts(name: str) -> Iterator[None]:
    with _lock:
        now = time.monotonic()
        while _attempts and _attempts[0][0] < now - 60:
            _attempts.popleft()
        if len(_attempts) >= 60 or sum(n == name for _, n in _attempts) >= 8 or not _slots.acquire(False):
            raise HTTPException(429, "Слишком много попыток. Повторите через минуту")
        _attempts.append((now, name))
    try:
        yield
        with _lock, suppress(ValueError):
            _attempts.remove((now, name))
    finally:
        _slots.release()


class Credentials(BaseModel):
    login: str
    password: SecretStr


@router.post("/auth/login", dependencies=[Depends(require_owner), Depends(configured)])
def login(data: Credentials) -> dict[str, str]:
    name = data.login.strip().lower()
    password = data.password.get_secret_value()
    denied = HTTPException(401, "Неверный логин или пароль")
    if len(name) > 128 or len(password) > 1024:
        raise denied
    with limit_attempts(name):
        key = ""
        with engine.begin() as conn:
            if name == owner().lower():
                if not hmac.compare_digest(os.environ["LOGIN_PASSWORD"].encode(), password.encode()):
                    raise denied
            else:
                row = conn.execute(
                    text("""
                    SELECT id, password_hash, enabled FROM workspace_members WHERE login=:name FOR UPDATE
                """),
                    {"name": name},
                ).first()
                stored = row.password_hash if row else "0" * 32
                candidate = password_hash(password, stored.split(":")[0])
                if not hmac.compare_digest(stored, candidate) or not row or not row.enabled:
                    raise denied
                key = row.id
                conn.execute(text("UPDATE workspace_members SET last_login=now() WHERE id=:id"), {"id": key})
            token = secrets.token_urlsafe(32)
            conn.execute(text("DELETE FROM web_sessions WHERE expires <= now()"))
            conn.execute(
                text("""INSERT INTO web_sessions (digest,account,expires)
                VALUES (:digest,:key,now()+interval '7 days')"""),
                {"digest": digest(token), "key": key},
            )
        return {"token": token}


@router.delete("/auth/logout")
def logout(x_jobpilot_session: str = Header()) -> dict[str, bool]:
    with workspace(""), engine.begin() as conn:
        conn.execute(
            text("DELETE FROM web_sessions WHERE digest=:digest"), {"digest": digest(x_jobpilot_session)}
        )
    return {"ok": True}


def owner_info() -> dict[str, Any]:
    return {"id": "owner", "login": owner(), "role": "superadmin", "enabled": True, "last_login": None}


@router.get("/account", dependencies=[Depends(configured)])
def account() -> dict[str, Any]:
    key = workspace_id.get()
    if not key:
        return owner_info()
    with workspace(""), engine.connect() as conn:
        name = conn.scalar(text("SELECT login FROM workspace_members WHERE id=:id"), {"id": key})
    return {"id": key, "login": name, "role": "user"}


@admin.get("")
def directory() -> dict[str, Any]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("""SELECT id,login,enabled,created_at,last_login FROM workspace_members
                                    ORDER BY created_at DESC""")
        ).mappings()
        users = [owner_info(), *(dict(r, role="user") for r in rows)]
        events = conn.execute(
            text("""SELECT login,action,created_at FROM account_events
                                       ORDER BY id DESC LIMIT 20""")
        ).mappings()
        return {"users": users, "events": [dict(r) for r in events]}


@admin.post("", status_code=201)
def create(data: Credentials) -> dict[str, str]:
    if not settings().embedded_searches:
        raise HTTPException(503, "Для аккаунтов нужен встроенный планировщик")
    name = data.login.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._@+-]{2,63}", name):
        raise HTTPException(400, "Логин — от 3 до 64 символов латиницей, начиная с буквы или цифры")
    key = uuid4().hex
    with engine.begin() as conn:
        if name == owner().lower() or not conn.scalar(
            text("""INSERT INTO workspace_members
            (id,login,password_hash,enabled,created_at) VALUES (:key,:name,:hash,true,now())
            ON CONFLICT (login) DO NOTHING RETURNING id"""),
            {"key": key, "name": name, "hash": new_hash(data.password)},
        ):
            raise HTTPException(409, "Логин уже занят")
        migrate(conn, key, create=True)
        conn.execute(
            text("INSERT INTO account_events(login,action,created_at) VALUES (:name,'create',now())"),
            {"name": name},
        )
    return {"id": key}


class PasswordUpdate(BaseModel):
    current: SecretStr
    password: SecretStr


@router.put("/account/password", dependencies=[Depends(configured)])
def update_password(data: PasswordUpdate) -> dict[str, bool]:
    key = workspace_id.get()
    if not key:
        raise HTTPException(403, "Пароль владельца задаётся на сервере")
    current = data.current.get_secret_value()
    with limit_attempts("id:" + key), workspace(""), engine.begin() as conn:
        row = conn.execute(
            text("""SELECT login, password_hash FROM workspace_members
            WHERE id=:key AND enabled FOR UPDATE"""),
            {"key": key},
        ).first()
        if (
            not row
            or len(current) > 256
            or not hmac.compare_digest(
                row.password_hash, password_hash(current, row.password_hash.split(":")[0])
            )
        ):
            raise HTTPException(400, "Неверный текущий пароль")
        if current == data.password.get_secret_value():
            raise HTTPException(400, "Новый пароль должен отличаться от текущего")
        conn.execute(
            text("UPDATE workspace_members SET password_hash=:hash WHERE id=:key"),
            {"key": key, "hash": new_hash(data.password)},
        )
        conn.execute(text("DELETE FROM web_sessions WHERE account=:key"), {"key": key})
        conn.execute(
            text("INSERT INTO account_events(login,action,created_at) VALUES (:name,'password',now())"),
            {"name": row.login},
        )
    return {"ok": True}


class Change(BaseModel):
    enabled: bool | None = None
    password: SecretStr | None = None


@admin.put("/{key}")
def change(key: str, data: Change) -> dict[str, bool]:
    if key == "owner":
        raise HTTPException(403, "Аккаунт владельца защищён")
    if (data.enabled is None) == (data.password is None):
        raise HTTPException(400, "Выберите одно действие")
    with engine.begin() as conn:
        name = conn.scalar(text("SELECT login FROM workspace_members WHERE id=:id FOR UPDATE"), {"id": key})
        if name is None:
            raise HTTPException(404, "Аккаунт не найден")
        if data.enabled is not None:
            action = "enable" if data.enabled else "disable"
            conn.execute(
                text("UPDATE workspace_members SET enabled=:enabled WHERE id=:id"),
                {"id": key, "enabled": data.enabled},
            )
        else:
            action = "reset"
            conn.execute(
                text("UPDATE workspace_members SET password_hash=:hash WHERE id=:id"),
                {"id": key, "hash": new_hash(data.password)},
            )
        if action != "enable":
            conn.execute(text("DELETE FROM web_sessions WHERE account=:id"), {"id": key})
        conn.execute(
            text("INSERT INTO account_events(login,action,created_at) VALUES (:name,:action,now())"),
            {"name": name, "action": action},
        )
    return {"ok": True}


router.include_router(admin)
