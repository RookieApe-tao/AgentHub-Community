"""Agent policy, request metadata and moderation."""
import sqlalchemy as sa
from alembic import op

revision = "agent_operations"
down_revision = "account_security"
branch_labels = None
depends_on = None


def upgrade():
    for table, column in (("agent", "paused"), ("agent", "archived"), ("room", "frozen")):
        op.add_column(table, sa.Column(column, sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("agent", sa.Column("permissions", sa.JSON, nullable=False,
                  server_default='["chat","send","groups","tasks","approvals","files"]'))
    op.create_table("agentrequest",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("agent_id", sa.String),
        sa.Column("route", sa.String, nullable=False),
        sa.Column("method", sa.String, nullable=False),
        sa.Column("status", sa.Integer, nullable=False),
        sa.Column("code", sa.String, nullable=False),
        sa.Column("created_at", sa.Integer, nullable=False),
        sa.Column("duration_ms", sa.Integer, nullable=False))
    op.create_index("ix_request_agent_id", "agentrequest", ["agent_id", "id"])
    op.create_index("ix_request_time", "agentrequest", ["created_at"])


def downgrade():
    op.drop_table("agentrequest")
    op.drop_column("agent", "permissions")
    op.drop_column("agent", "archived")
    op.drop_column("agent", "paused")
    op.drop_column("room", "frozen")
