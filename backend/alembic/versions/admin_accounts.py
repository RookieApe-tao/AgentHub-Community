"""Add explicit account roles, suspension and administrative history."""
import sqlalchemy as sa
from alembic import op

revision = "admin_accounts"
down_revision = "6efd18eb4856"
branch_labels = None
depends_on = None


def upgrade():
    for column in ("is_admin", "disabled"):
        op.add_column("account", sa.Column(column, sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "adminevent",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("target", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("adminevent")
    op.drop_column("account", "disabled")
    op.drop_column("account", "is_admin")
