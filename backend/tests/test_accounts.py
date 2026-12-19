"""Web accounts. PostgreSQL tests require a disposable TEST_POSTGRES_URL."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from test_resumes import pdf_bytes

from jobpilot import accounts, api, db, workspaces
from jobpilot.config import schema_name, settings, workspace, workspace_id
from jobpilot.services import bootstrap


def test_workspace_settings_are_scoped(tmp_path, monkeypatch):
    base = settings()
    monkeypatch.setattr(base, "data_dir", tmp_path)
    monkeypatch.setattr(base, "telegram_bot_token", SecretStr("private"))
    key = uuid4().hex
    with workspace(key):
        assert settings().data_dir == tmp_path / "accounts" / schema_name(key)
        assert not settings().telegram_bot_token.get_secret_value()
        with workspace(""):
            assert settings() is base
        assert workspace_id.get() == key
    assert workspace_id.get() == ""
    assert settings() is base
    with pytest.raises(ValueError):
        schema_name("public")


@pytest.fixture
def web_db(tmp_path, monkeypatch):
    if not os.getenv("TEST_POSTGRES_URL"):
        pytest.skip("Requires disposable PostgreSQL")
    url = make_url(os.environ["TEST_POSTGRES_URL"])
    schema = "test_" + uuid4().hex
    scoped = url.update_query_dict({"options": "-csearch_path=" + schema})
    engine = create_engine(scoped, pool_size=1, max_overflow=1)
    event.listen(engine, "begin", db.select_workspace)
    factory = sessionmaker(engine, expire_on_commit=False)
    for module in (db, accounts, workspaces):
        monkeypatch.setattr(module, "engine", engine)
    for module in (db, workspaces):
        monkeypatch.setattr(module, "SessionLocal", factory)
    for key, value in dict(
        auth_required=True,
        api_token=SecretStr(uuid4().hex),
        database_url=scoped.render_as_string(hide_password=False),
        database_url_unpooled="",
        embedded_searches=True,
        data_dir=tmp_path,
        store_resume_files_in_db=True,
    ).items():
        monkeypatch.setattr(settings(), key, value)
    monkeypatch.setenv("LOGIN_USER", "existing")
    monkeypatch.setenv("LOGIN_PASSWORD", uuid4().hex)
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    with engine.begin() as conn:
        conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    try:
        command.upgrade(cfg, "0018_cv_case_cache")
        with factory() as session:
            bootstrap(session)
        client = TestClient(
            api.app, headers={"Authorization": "Bearer " + settings().api_token.get_secret_value()}
        )
        assert client.put("/profile", json={"full_name": "Original owner"}).is_success
        command.upgrade(cfg, "head")
        yield client
        client.close()
    finally:
        with engine.begin() as conn:
            if conn.scalar(text("SELECT to_regclass('workspace_members')")):
                for key in conn.scalars(text("SELECT id FROM workspace_members")).all():
                    conn.exec_driver_sql(f'DROP SCHEMA "{schema_name(key)}" CASCADE')
            conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        engine.dispose()


def test_accounts_upgrade_isolation_and_revocation(web_db, tmp_path):
    client = web_db
    password = uuid4().hex

    def login(name, secret=password):
        result = client.post("/auth/login", json={"login": name, "password": secret})
        assert result.status_code == 200, result.text
        return {"X-JobPilot-Session": result.json()["token"]}

    root = login("existing", os.environ["LOGIN_PASSWORD"])
    assert client.get("/account", headers=root).json()["role"] == "superadmin"
    assert client.get("/profile", headers=root).json()["full_name"] == "Original owner"
    directory = "/admin/accounts"
    assert client.put(directory + "/owner", headers=root, json={"enabled": False}).status_code == 403

    def create(name):
        return client.post(directory, headers=root, json={"login": name, "password": password})

    assert create("EXISTING").status_code == 409
    key = create("Alice").json()["id"]
    assert create("alice").status_code == 409
    assert create("Bob").status_code == 201
    alice, bob = login("alice"), login("bob")
    assert client.get(directory, headers=alice).status_code == 403
    assert client.get("/mobile-devices", headers=alice).status_code == 403
    assert client.post("/assistant/develop", headers=alice, json={}).status_code == 403
    assert client.get("/profile", headers={"X-JobPilot-Session": "fake"}).status_code == 401
    assert client.get("/profile", headers=alice).json()["full_name"] is None
    content = pdf_bytes()
    upload = client.post("/resumes", files={"file": ("alice.pdf", content, "application/pdf")}, headers=alice)
    assert upload.status_code == 200, upload.text
    resume = upload.json()
    path = "/resumes/" + resume["id"] + "/file"
    assert (
        tmp_path / "accounts" / schema_name(key) / "resumes" / resume["storage_key"]
    ).read_bytes() == content
    workspaces.upgrade_members()
    for headers in (root, bob):
        assert client.get("/resumes", headers=headers).json() == []
        assert client.get(path, headers=headers).status_code == 404
        assert client.get("/searches", headers=headers).json() == []
    assert client.get("/searches", headers=alice).json()
    assert client.get(path, headers=alice).content == content
    assert client.get("/profile", headers=root).json()["full_name"] == "Original owner"
    entry = directory + "/" + key
    for enabled in (False, True):
        assert client.put(entry, headers=root, json={"enabled": enabled}).is_success
        assert client.get("/profile", headers=alice).status_code == 401
        if not enabled:
            assert (
                client.post("/auth/login", json={"login": "alice", "password": password}).status_code == 401
            )
    alice = login("alice")
    new = uuid4().hex
    assert client.put(entry, headers=root, json={"password": new}).is_success
    assert client.get("/profile", headers=alice).status_code == 401
    renewed = login("alice", new)
    assert client.get(path, headers=renewed).content == content
    own = uuid4().hex
    assert (
        client.put(
            "/account/password", headers=renewed, json={"current": password, "password": own}
        ).status_code
        == 400
    )
    assert client.put("/account/password", headers=renewed, json={"current": new, "password": own}).is_success
    assert client.get("/profile", headers=renewed).status_code == 401
    renewed = login("alice", own)
    assert client.delete("/auth/logout", headers=renewed).is_success
    assert client.get("/profile", headers=renewed).status_code == 401
    report = client.get(directory, headers=root)
    assert "password_hash" not in report.text and password not in report.text
    assert [e["action"] for e in report.json()["events"]] == [
        "password",
        "reset",
        "enable",
        "disable",
        "create",
        "create",
    ]


def test_worker_keeps_workspace_across_commits(web_db, monkeypatch):
    from jobpilot import search_runtime
    from jobpilot.models import Candidate, Resume, SavedSearch

    created = web_db.post("/admin/accounts", json={"login": "queue-user", "password": uuid4().hex})
    key = created.json()["id"]
    monkeypatch.setattr(search_runtime, "SessionLocal", db.SessionLocal)
    observed = []

    def observe(search_id):
        with db.SessionLocal() as session:
            observed.append((workspace_id.get(), session.get(SavedSearch, search_id).status))
            session.commit()
            observed.append(session.get(Candidate, 1).facts["full_name"])

    monkeypatch.setattr(search_runtime, "run_saved_search", observe)
    runtime = search_runtime.SearchRuntime()
    try:
        with workspace(key), db.SessionLocal() as session:
            resume = Resume(variant="general", filename="cv.pdf", storage_key="cv.pdf", sha256="f" * 64)
            session.add(resume)
            session.flush()
            search = SavedSearch(name="Member search", filters={}, resume_id=resume.id)
            session.add(search)
            session.commit()
            assert runtime.enqueue(search.id)
        assert runtime.executor.submit(workspace_id.get).result(timeout=5) == ""
        assert observed == [(key, "queued"), None]
        assert web_db.get("/searches").json() == []
    finally:
        runtime.stop()
