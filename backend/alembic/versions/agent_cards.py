"""Owner-defined assistant capabilities and polling expectations."""
from alembic import op
import sqlalchemy as sa

revision = "agent_cards"
down_revision = "workspace_settings"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("platform", "capabilities"):
        op.add_column("agent", sa.Column(name, sa.String(), nullable=False, server_default=""))
    op.add_column("agent", sa.Column("poll_seconds", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    for name in ("platform", "capabilities", "poll_seconds"):
        op.drop_column("agent", name)
