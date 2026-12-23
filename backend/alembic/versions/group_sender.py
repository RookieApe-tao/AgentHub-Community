"""Record authenticated mention authors and human mention targets."""
from alembic import op
import sqlalchemy as sa

revision = "group_sender"
down_revision = "agent_api_base"
branch_labels = depends_on = None


def upgrade():
    # Old mentions lack a source message key. Matching by body could misattribute them.
    op.add_column("grouprequest", sa.Column("sender_id", sa.String(), nullable=True))
    op.add_column("groupmessage", sa.Column("user_ids", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("groupmessage", "user_ids")
    op.drop_column("grouprequest", "sender_id")
