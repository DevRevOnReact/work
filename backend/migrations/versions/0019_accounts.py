"""Central login directory. Existing workspace stays in the original schema."""

import sqlalchemy as sa
from alembic import context, op

revision = "0019_accounts"
down_revision = "0018_cv_case_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if context.config.attributes.get("member"):
        return
    op.create_table(
        "workspace_members",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("login", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(192), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "web_sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("account", sa.String(32), nullable=False, index=True),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=False, index=True),
    )
    op.create_table(
        "account_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("login", sa.String(64), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    if not context.config.attributes.get("member"):
        if not context.is_offline_mode() and op.get_bind().scalar(sa.text("SELECT count(*) FROM workspace_members")):
            raise RuntimeError("Cannot drop the account directory while member workspaces exist")
        op.drop_table("account_events")
        op.drop_table("web_sessions")
        op.drop_table("workspace_members")
