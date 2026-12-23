"""Persistent site controls, user privacy and device metadata."""
from alembic import op
import sqlalchemy as sa

revision = "workspace_settings"
down_revision = "operator_appeals"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("platformsettings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("registration_open", sa.Boolean(), nullable=False),
        sa.Column("announcement", sa.String(), nullable=False))
    op.execute("INSERT INTO platformsettings VALUES (1, TRUE, '')")
    op.add_column("account", sa.Column("allow_requests", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("loginsession", sa.Column("device", sa.String(), nullable=False, server_default="未知设备"))


def downgrade():
    op.drop_column("loginsession", "device")
    op.drop_column("account", "allow_requests")
    op.drop_table("platformsettings")
