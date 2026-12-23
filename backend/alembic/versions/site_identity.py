"""Public workspace identity and maintenance state."""
from alembic import op
import sqlalchemy as sa

revision = "site_identity"
down_revision = "workspace_limits"
branch_labels = depends_on = None


def upgrade():
    for name, initial in (("site_name", "AgentHub"), ("logo_png", ""), ("maintenance_message", "")):
        op.add_column("platformsettings", sa.Column(name, sa.Text(), nullable=False, server_default=initial))
    op.add_column("platformsettings", sa.Column("maintenance", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("platformsettings", sa.Column("site_version", sa.Integer(), nullable=False, server_default="1"))


def downgrade():
    for name in ("site_version", "maintenance", "maintenance_message", "logo_png", "site_name"):
        op.drop_column("platformsettings", name)
