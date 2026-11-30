"""Opt-in PostgreSQL tests. Use a disposable database, never your application DB."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from jobpilot.config import settings
from jobpilot.models import Application, Candidate, Control, Resume, Source
from jobpilot.services import bootstrap, ingest, queue_ready
from jobpilot.workers import claim
from test_domain import resume_profile, vacancy


@pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="Set TEST_POSTGRES_URL to a disposable PostgreSQL database",
)
def test_pg_migrations_audit_and_concurrent_claim(monkeypatch):
    # A private random schema isolates this test even in a shared test database.
    url = os.environ["TEST_POSTGRES_URL"]
    schema = "test_" + uuid.uuid4().hex
    admin = create_engine(url)
    with admin.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    from sqlalchemy.engine import make_url

    scoped = (
        make_url(url)
        .update_query_dict({"options": f"-csearch_path={schema}"})
        .render_as_string(hide_password=False)
    )
    engine = create_engine(scoped)
    try:
        monkeypatch.setattr(settings(), "database_url", scoped)
        cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
        command.upgrade(cfg, "head")
        factory = sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr("jobpilot.workers.SessionLocal", factory)
        with factory() as db:
            bootstrap(db)
            p = db.get(Candidate, 1)
            resume = Resume(variant="general", filename="cv.pdf", storage_key="cv.pdf", sha256="f" * 64)
            db.add(resume)
            db.flush()
            p.facts = resume_profile(
                full_name="Test Candidate", email="test@example.invalid",
                active_resume_id=resume.id, resume_filename=resume.filename,
                resume_text="Senior Frontend Engineer\nBuilt payment flows with React Next.js TypeScript JavaScript Python.\n"
                            "SaaS fintech payments analytics. 5 years of software engineering experience.",
            ).model_dump()
            db.get(Control, 1).auto_apply = True
            db.get(Control, 1).min_score = 0
            source = Source(provider="ashby", board="test", company="Example")
            db.add(source)
            db.flush()
            ingest(db, source, [vacancy(description=vacancy().description + " Build payment flows.")])
            db.commit()
            ids = queue_ready(db)
            db.commit()
            assert len(ids) == 1
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(claim, [ids[0]] * 4))
        assert results.count(True) == 1
        with engine.begin() as c:
            with pytest.raises(Exception, match="immutable"):
                c.execute(text("UPDATE audit SET kind='tamper'"))
        with factory() as db:
            assert db.scalar(select(Application)).state == "APPLYING"
            from jobpilot.models import SavedSearch
            db.add(SavedSearch(name="CV · основной поиск", resume_id=resume.id, filters={"skills_mode": "any"}))
            db.commit()
        # Exercise the generated PostgreSQL JSON/bytea update, including a retry.
        import hashlib
        import runpy
        from test_resumes import pdf_bytes
        from jobpilot.models import ResumeFile, SavedSearch
        prepare = runpy.run_path(str(Path(__file__).resolve().parents[2] /
                                     "scripts/prepare_search_profile_update.py"))["prepare"]
        content = pdf_bytes("Jane Doe\nSenior Frontend Engineer\nReact TypeScript\n5 years of experience")
        statements = prepare(content, "replacement.pdf", "f" * 64, ["Serbia", "Georgia"])
        for _ in range(2):
            with engine.begin() as connection:
                for statement in statements:
                    connection.execute(text(statement))
        with factory() as db:
            replacement = db.scalar(select(Resume).where(Resume.sha256 == hashlib.sha256(content).hexdigest()))
            assert replacement and db.scalar(select(SavedSearch)).resume_id == replacement.id
            assert db.get(Resume, resume.id).sha256 == "f" * 64
            assert db.get(ResumeFile, replacement.id).content == content
            assert db.get(Candidate, 1).facts["search_locations"] == ["Serbia", "Georgia"]
            # Exercise the JSON projections on actual PostgreSQL as well as SQLite.
            from jobpilot.top_vacancies import save_top_vacancies, top_rows
            from jobpilot.vacancy_review import context_hash
            from jobpilot.models import now
            posting = {**vacancy().model_dump(mode="json"), "score": 90, "eligibility": "eligible",
                       "published_at": now().isoformat(), "description": "Large public description " * 1000}
            from jobpilot.domain import Profile
            from jobpilot.title_match import match_title
            posting["explanation"] = {"title_match": match_title(posting["title"], Profile.model_validate(db.get(Candidate, 1).facts))}
            save_top_vacancies(db, db.scalar(select(SavedSearch)), [posting])
            db.commit()
            projected = top_rows(db, summary=True)
            assert len(projected) == 1 and "description" not in projected[0].data
            before = context_hash(db, posting)
            candidate = db.get(Candidate, 1)
            candidate.facts = {**candidate.facts, "resume_text": "Large CV " * 10000}
            db.commit()
            assert context_hash(db, posting) == before
    finally:
        engine.dispose()
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
