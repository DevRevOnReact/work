"""Provision and maintain isolated PostgreSQL workspaces."""

from pathlib import Path
from threading import Lock

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from .config import schema_name, settings, workspace, workspace_id
from .db import SessionLocal, engine

_migration_lock = Lock()


def migrate(conn: Connection, key: str, *, create: bool = False) -> None:
    # The backend wheel in the VPS image and the source checkout use different roots.
    root = Path(__file__).resolve().parents[1]
    if not (root / "alembic.ini").exists():
        root = Path("/app/backend")
    schema = schema_name(key)
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.attributes.update(member=schema, connection=conn)
    original = conn.scalar(text("SHOW search_path"))
    if create:
        conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
    with _migration_lock:
        command.upgrade(cfg, "head")
    if create:
        from .companies import seed_companies
        from .search_setup import ensure_discovery_sources
        from .services import bootstrap

        with workspace(key), Session(conn, expire_on_commit=False) as db:
            bootstrap(db)
            ensure_discovery_sources(db)
            seed_companies(db)
            db.commit()
    conn.execute(text("SELECT set_config('search_path', :path, true)"), {"path": original})


def members(*, include_disabled: bool = False) -> list[str]:
    if engine.dialect.name != "postgresql" or not settings().auth_required:
        return []
    if workspace_id.get():
        raise RuntimeError("Only the host enumerates workspaces")
    with engine.connect() as conn:
        query = "SELECT id FROM workspace_members"
        return list(conn.scalars(text(query if include_disabled else query + " WHERE enabled")))


def upgrade_members() -> None:
    for key in members(include_disabled=True):
        with engine.begin() as conn:
            migrate(conn, key)
        with workspace(key), SessionLocal() as db:
            from .resumes import refresh_resume_records
            from .search_setup import ensure_resume_searches
            from .services import bootstrap

            refresh_resume_records(db)
            bootstrap(db)
            ensure_resume_searches(db)
            db.commit()
