"""Optional public API base shown in agent connection instructions."""
from alembic import op
import sqlalchemy as sa

revision = "agent_api_base"
down_revision = "thread_reads"
branch_labels = depends_on = None


def upgrade():
    op.add_column("platformsettings", sa.Column("agent_api_base", sa.Text(), nullable=False, server_default=""))


def downgrade():
    op.drop_column("platformsettings", "agent_api_base")
