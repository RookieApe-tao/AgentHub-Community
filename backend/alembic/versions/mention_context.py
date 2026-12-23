"""Anchor mentions to the exact group message for bounded context."""
from alembic import op
import sqlalchemy as sa

revision = "mention_context"
down_revision = "group_sender"
branch_labels = depends_on = None


def upgrade():
    op.add_column("grouprequest", sa.Column("source_id", sa.Integer(), nullable=True))
    op.create_index("ix_mention_context", "grouprequest", ["group_id", "agent_id", "source_id"])


def downgrade():
    op.drop_index("ix_mention_context", table_name="grouprequest")
    op.drop_column("grouprequest", "source_id")
