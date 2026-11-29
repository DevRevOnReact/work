"""Retain raw vacancies, whole-resume assessments and recruitment outcomes."""
from alembic import op
import sqlalchemy as sa
import hashlib
import json

revision = "0017_search_evidence"
down_revision = "0016_job_source_data"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("vacancy_records", sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("data", sa.JSON(), nullable=False), sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False))
    op.create_table("search_assessments",
        sa.Column("search_id", sa.String(36), sa.ForeignKey("saved_searches.id"), primary_key=True),
        sa.Column("vacancy_id", sa.String(64), sa.ForeignKey("vacancy_records.id"), primary_key=True),
        sa.Column("resume_id", sa.String(36), sa.ForeignKey("resumes.id"), nullable=False),
        sa.Column("category", sa.String(24), nullable=False), sa.Column("pool", sa.String(24), nullable=False),
        sa.Column("score_min", sa.Integer(), nullable=False), sa.Column("score_max", sa.Integer(), nullable=False),
        sa.Column("explanation", sa.JSON(), nullable=False), sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_search_assessments_category", "search_assessments", ["category"])
    op.create_index("ix_search_assessments_pool", "search_assessments", ["pool"])
    op.create_table("recruitment_outcomes", sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("vacancy_id", sa.String(64), sa.ForeignKey("vacancy_records.id"), nullable=False),
        sa.Column("search_id", sa.String(36), sa.ForeignKey("saved_searches.id"), nullable=False),
        sa.Column("resume_id", sa.String(36), sa.ForeignKey("resumes.id"), nullable=False),
        sa.Column("application_id", sa.String(36), sa.ForeignKey("applications.id")),
        sa.Column("status", sa.String(32), nullable=False), sa.Column("note", sa.Text(), nullable=False),
        sa.Column("scoring_version", sa.String(40), nullable=False), sa.Column("assessment", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_recruitment_outcomes_vacancy_id", "recruitment_outcomes", ["vacancy_id"])
    # URL/requisition identities supersede old company+title keys without dropping history.
    connection = op.get_bind()
    reviews = sa.table("vacancy_reviews", sa.column("id"), sa.column("data", sa.JSON()), sa.column("identity_key"), sa.column("notification_id"))
    seen = sa.table("notification_seen", sa.column("id", sa.String(64)))
    existing = set(connection.scalars(sa.select(seen.c.id)))
    aliases = set()
    def key_for(job):
        from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
        p = urlsplit(job.get("canonical_url", "").strip())
        query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not k.casefold().startswith("utm_") and k.casefold() not in {"source", "ref", "referrer", "gh_src"}]
        url = urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), urlencode(sorted(query)), ""))
        parts = ["ats", job["provider"], job["external_id"]] if job.get("provider") in {"greenhouse", "ashby", "lever", "linkedin"} and job.get("external_id") else ["url", url]
        return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest(), url
    def remember(job, channel="telegram"):
        identity, url = key_for(job)
        aliases.add(hashlib.sha256(f"{channel}-vacancy-role-v3:{identity}".encode()).hexdigest())
        aliases.add(hashlib.sha256(f"{channel}-vacancy-url-v2:{url}".encode()).hexdigest())
    for row in connection.execute(sa.select(reviews)).mappings():
        identity, _ = key_for(row["data"])
        connection.execute(reviews.update().where(reviews.c.id == row["id"]).values(identity_key=identity))
        if row["notification_id"]:
            remember(row["data"])
    for table_name, column in (("top_vacancies", "data"), ("saved_searches", "results")):
        snapshots = sa.table(table_name, sa.column("id"), sa.column(column, sa.JSON()))
        for row in connection.execute(sa.select(snapshots)).mappings():
            values = row[column] if isinstance(row[column], list) else [row[column]]
            for job in values:
                if not isinstance(job, dict):
                    continue
                _, url = key_for(job)
                old_key = hashlib.sha256(f"telegram-top-v1:{job.get('canonical_url', '')}".encode()).hexdigest()
                url_key = hashlib.sha256(f"telegram-vacancy-url-v2:{url}".encode()).hexdigest()
                if old_key in existing or url_key in existing:
                    remember(job)
    if aliases - existing:
        connection.execute(seen.insert(), [{"id": key} for key in sorted(aliases - existing)])


def downgrade() -> None:
    op.drop_table("recruitment_outcomes")
    op.drop_table("search_assessments")
    op.drop_table("vacancy_records")
