"""Configurable attachment, assistant and group limits."""
import sqlalchemy as sa
from alembic import op

revision = "workspace_limits"
down_revision = "platform_defaults"
branch_labels = depends_on = None


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.alter_column("platformsettings", "upload_kib", type_=sa.BigInteger())
    op.add_column("platformsettings", sa.Column("agent_limit", sa.Integer()))
    for key, value in (("group_users", 100), ("group_agents", 30)):
        op.add_column("platformsettings", sa.Column(key, sa.Integer(), nullable=False, server_default=str(value)))


def downgrade():
    for key in ("group_agents", "group_users", "agent_limit"):
        op.drop_column("platformsettings", key)
    if op.get_bind().dialect.name == "postgresql":
        op.execute("UPDATE platformsettings SET upload_kib=least(upload_kib,512)")
        op.alter_column("platformsettings", "upload_kib", type_=sa.Integer())
