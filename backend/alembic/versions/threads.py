from alembic import op
import sqlalchemy as sa

revision = "threads"
down_revision = "upload_window"


def upgrade():
    op.create_table("agentthread", sa.Column("id", sa.String(), primary_key=True),
                    sa.Column("agent_id", sa.String(), sa.ForeignKey("agent.id"), nullable=False, index=True),
                    sa.Column("name", sa.String(), nullable=False))
    op.add_column("agentmessage", sa.Column("thread_id", sa.String(), nullable=False, server_default=""))


def downgrade():
    op.drop_column("agentmessage", "thread_id")
    op.drop_table("agentthread")
