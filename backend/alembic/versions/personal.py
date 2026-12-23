"""Friend-visible profile signature."""
from alembic import op
import sqlalchemy as sa

revision = "personal"
down_revision = "task_planner"


def upgrade():
    op.add_column("account", sa.Column("closed", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("account", sa.Column("signature", sa.String(120), nullable=False, server_default=""))


def downgrade():
    op.drop_column("account", "closed")
    op.drop_column("account", "signature")
