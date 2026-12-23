"""Private contact preferences, portraits and group bulletins."""
from alembic import op
import sqlalchemy as sa

revision = "social"
down_revision = "ops_chat"
branch_labels = depends_on = None


def upgrade():
    op.add_column("room",sa.Column("bulletin",sa.Text(),nullable=False,server_default=""))
    op.create_table("contactpref",
        sa.Column("owner",sa.String(),sa.ForeignKey("account.id"),primary_key=True),
        sa.Column("peer",sa.String(),sa.ForeignKey("account.id"),primary_key=True),
        sa.Column("remark",sa.String(40),nullable=False,server_default=""),
        sa.Column("blocked",sa.Boolean(),nullable=False,server_default=sa.false()))
    op.create_table("portrait",
        sa.Column("kind",sa.String(8),primary_key=True),
        sa.Column("target",sa.String(),primary_key=True),
        sa.Column("version",sa.String(32),nullable=False),
        sa.Column("png",sa.LargeBinary(),nullable=False))


def downgrade():
    if op.get_bind().dialect.name=="postgresql":
        op.execute("DROP FUNCTION IF EXISTS public.hub_readers(text,text)")
        op.execute("DROP FUNCTION IF EXISTS public.hub_blocked(text)")
    op.drop_table("portrait")
    op.drop_table("contactpref")
    op.drop_column("room","bulletin")
