from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Connection
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import schema_name, settings, workspace_id


class Base(DeclarativeBase):
    pass


engine = create_engine(settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def session() -> Generator[Session, None, None]:
    with SessionLocal() as db:
        yield db


# Each transaction, including those started after commit(), must re-enter the
# workspace. Never fall back to public when a member table is missing.
@event.listens_for(engine, "begin")
def select_workspace(conn: Connection) -> None:
    key = workspace_id.get()
    if key:
        if conn.dialect.name != "postgresql":
            raise RuntimeError("Member workspaces require PostgreSQL")
        conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema_name(key)}"')
