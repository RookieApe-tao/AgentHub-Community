"""Provider settings, correlated generations and audit entries."""
from alembic import op
import sqlalchemy as sa

revision = "connectors"
down_revision = "threads"


def strings(names):
    return [sa.Column(k, sa.String(), nullable=False) for k in names.split()]


def upgrade():
    op.create_table("connector",
        sa.Column("agent_id", sa.String(), sa.ForeignKey("agent.id"), primary_key=True),
        *strings("owner mode provider model role team tags encrypted reset revision"),
        sa.Column("stream", sa.Boolean(), nullable=False),
        sa.Column("remaining", sa.Integer()),
        sa.Column("updated", sa.Integer(), nullable=False))
    op.create_table("connectoraudit",
        sa.Column("id", sa.String(), primary_key=True),
        *strings("agent_id owner action"),
        sa.Column("created", sa.Integer(), nullable=False))
    op.create_table("generation",
        sa.Column("prompt", sa.Integer(), sa.ForeignKey("agentmessage.id"), primary_key=True),
        *strings("owner agent_id thread_id revision source state partial error cost"),
        sa.Column("isolated", sa.Boolean(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("answer", sa.Integer()),
        sa.Column("tokens", sa.Integer()),
        sa.Column("started", sa.Integer(), nullable=False),
        sa.Column("duration", sa.BigInteger()))
    op.create_index("ix_generation_thread", "generation", ["agent_id", "thread_id", "prompt"])


def downgrade():
    op.drop_table("generation")
    op.drop_table("connectoraudit")
    op.drop_table("connector")
