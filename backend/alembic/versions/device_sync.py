from alembic import op
import sqlalchemy as sa

revision="device_sync"
down_revision="library"


def upgrade():
    op.create_table("devicevalue", sa.Column("owner",sa.String(),primary_key=True),
        sa.Column("key",sa.String(),primary_key=True),sa.Column("value",sa.String(),nullable=False),
        sa.Column("version",sa.Integer(),nullable=False))


def downgrade():
    op.drop_table("devicevalue")
