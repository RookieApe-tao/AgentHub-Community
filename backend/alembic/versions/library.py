from alembic import op
import sqlalchemy as sa

revision="library"
down_revision="ecosystem"


def upgrade():
    op.create_table("resource",sa.Column("id",sa.String(),primary_key=True),
        sa.Column("owner",sa.String(),nullable=False,index=True),
        *(sa.Column(k,sa.String(),nullable=False) for k in ("kind","title","tags","body","source")),
        sa.Column("version",sa.Integer(),nullable=False),
        sa.Column("agents",sa.JSON(),nullable=False),sa.Column("history",sa.JSON(),nullable=False))


def downgrade():
    op.drop_table("resource")
