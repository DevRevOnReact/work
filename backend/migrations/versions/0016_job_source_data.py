"""Preserve source application URLs, expiry and structured remote restrictions."""
import sqlalchemy as sa
from alembic import op

revision = "0016_job_source_data"
down_revision = "0015_assistant_devices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("source_data", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("jobs", "source_data")
