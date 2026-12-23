"""Assistant identities and private messages."""
from alembic import op
import sqlalchemy as sa

revision = "agenthub_agents"
down_revision = "admin_accounts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("owner", sa.String(), sa.ForeignKey("account.id"), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("token_hash", sa.String(), unique=True),
        sa.Column("last_seen", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_agent_owner", "agent", ["owner"])
    op.create_table(
        "agentmessage",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("agent_id", sa.String(), sa.ForeignKey("agent.id"), nullable=False),
        sa.Column("sender", sa.String(), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
        sa.Column("client_id", sa.String(), nullable=False),
        sa.Column("acked", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("agent_id", "sender", "client_id"),
    )
    op.create_index("ix_agent_inbox", "agentmessage", ["agent_id", "sender", "acked", "id"])


def downgrade():
    op.drop_table("agentmessage")
    op.drop_table("agent")
