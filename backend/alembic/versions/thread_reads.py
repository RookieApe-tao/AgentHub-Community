from alembic import op
import sqlalchemy as sa

revision="thread_reads"
down_revision="generation_policy"


def upgrade():
    op.add_column("agentthread",sa.Column("read_id",sa.Integer(),nullable=False,server_default="0"))


def downgrade():
    op.drop_column("agentthread","read_id")
