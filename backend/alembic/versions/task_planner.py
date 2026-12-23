"""Durable delayed runs, dependencies and owner-scoped blueprints."""
from alembic import op
import sqlalchemy as sa

revision = "task_planner"
down_revision = "social"
branch_labels = depends_on = None


def upgrade():
    op.add_column("task",sa.Column("plan",sa.JSON(),nullable=False,server_default="{}"))
    op.add_column("task",sa.Column("wake_at",sa.BigInteger()))
    op.create_index("ix_task_wake","task",["wake_at","owner"])
    op.create_table("tasktemplate",sa.Column("id",sa.String(),primary_key=True),
                    sa.Column("owner",sa.String(),sa.ForeignKey("account.id"),nullable=False,index=True),
                    sa.Column("name",sa.String(128),nullable=False),
                    sa.Column("draft",sa.JSON(),nullable=False),
                    sa.UniqueConstraint("owner","name"))
    for name,value in (("retry_seconds",60),("offline_seconds",300)):
        op.add_column("opspolicy",sa.Column(name,sa.Integer(),nullable=False,server_default=str(value)))


def downgrade():
    if op.get_bind().dialect.name=="postgresql":
        op.execute("DROP FUNCTION IF EXISTS public.hub_schedule_owners(bigint)")
    for field in ("retry_seconds","offline_seconds"):
        op.drop_column("opspolicy",field)
    op.drop_table("tasktemplate")
    op.drop_index("ix_task_wake",table_name="task")
    op.drop_column("task","wake_at")
    op.drop_column("task","plan")
