"""Reuse validated case content without persisting additional source resumes."""
from alembic import op
import sqlalchemy as sa

revision = "0018_cv_case_cache"
down_revision = "0017_search_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("cv_case_cache", sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("projects", sa.JSON(), nullable=False), sa.Column("note", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_cv_case_cache_expires_at", "cv_case_cache", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_cv_case_cache_expires_at", table_name="cv_case_cache")
    op.drop_table("cv_case_cache")
