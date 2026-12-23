"""Admin insights: auth evidence, timestamps, notifications and query indexes.

Historical timestamps are intentionally nullable and are NOT backfilled: the migration
time is not evidence of when an account registered, logged in, or a task finished.
"""
import sqlalchemy as sa
from alembic import op

revision = "admin_insights"
down_revision = "agent_operations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("account", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("loginsession", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("task", sa.Column("terminal_at", sa.BigInteger(), nullable=True))

    op.create_table("loginevent",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_id", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("method", sa.String(length=16), nullable=False, server_default="password"),
        sa.Column("reason", sa.String(length=32), nullable=False, server_default=""),
    )
    op.create_index("ix_login_event_account_time", "loginevent", ["account_id", "occurred_at"])
    op.create_index("ix_login_event_time", "loginevent", ["occurred_at"])

    op.create_table("notification",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(length=100), nullable=False),
        sa.Column("body", sa.String(length=1000), nullable=False),
        sa.Column("recipient", sa.String(), sa.ForeignKey("account.id"), nullable=True),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_notification_recipient", "notification", ["recipient"])
    op.create_index("ix_notification_created_at", "notification", ["created_at"])

    # Indexes for the dashboard windows and server-side list ordering.
    op.create_index("ix_account_created_at", "account", ["created_at"])
    op.create_index("ix_loginsession_owner", "loginsession", ["owner"])
    op.create_index("ix_task_created_at", "task", ["created_at"])
    op.create_index("ix_agent_last_seen", "agent", ["last_seen"])
    op.create_index("ix_room_owner", "room", ["owner"])
    op.create_index("ix_message_created_at", "message", ["created_at"])
    op.create_index("ix_agentmessage_created_at", "agentmessage", ["created_at"])
    op.create_index("ix_groupmessage_created_at", "groupmessage", ["created_at"])
    op.create_index("ix_chatfile_owner", "chatfile", ["owner"])
    op.create_index("ix_adminevent_target", "adminevent", ["target", "id"])
    op.create_index("ix_appeal_status_created", "appeal", ["status", "created_at"])

    # terminal_at is evidence only from this migration onward. It is never guessed
    # for historical tasks; the dashboard cohort metric does not depend on it.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE OR REPLACE FUNCTION public.hub_task_terminal_at() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.status IN ('done', 'failed', 'cancelled') THEN
                    IF TG_OP = 'INSERT' THEN
                        NEW.terminal_at := COALESCE(NEW.terminal_at, floor(extract(epoch FROM now()))::bigint);
                    ELSIF OLD.status NOT IN ('done', 'failed', 'cancelled') THEN
                        NEW.terminal_at := floor(extract(epoch FROM now()))::bigint;
                    ELSE
                        NEW.terminal_at := OLD.terminal_at;
                    END IF;
                ELSE
                    NEW.terminal_at := NULL;
                END IF;
                RETURN NEW;
            END $$
        """)
        op.execute("DROP TRIGGER IF EXISTS task_terminal_at ON task")
        op.execute("""
            CREATE TRIGGER task_terminal_at BEFORE INSERT OR UPDATE OF status ON task
            FOR EACH ROW EXECUTE FUNCTION public.hub_task_terminal_at()
        """)
    else:
        # SQLite has no PL/pgSQL; AFTER triggers give the same observable semantics.
        op.execute("""
            CREATE TRIGGER IF NOT EXISTS task_terminal_at_ai AFTER INSERT ON task
            WHEN NEW.status IN ('done', 'failed', 'cancelled') AND NEW.terminal_at IS NULL
            BEGIN
                UPDATE task SET terminal_at = CAST(strftime('%s', 'now') AS INTEGER) WHERE id = NEW.id;
            END
        """)
        op.execute("""
            CREATE TRIGGER IF NOT EXISTS task_terminal_at_au AFTER UPDATE OF status ON task
            BEGIN
                UPDATE task SET terminal_at = CASE
                    WHEN NEW.status IN ('done', 'failed', 'cancelled') THEN
                        CASE WHEN OLD.status NOT IN ('done', 'failed', 'cancelled')
                             THEN CAST(strftime('%s', 'now') AS INTEGER)
                             ELSE OLD.terminal_at END
                    ELSE NULL END
                WHERE id = NEW.id;
            END
        """)


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS task_terminal_at ON task")
        op.execute("DROP FUNCTION IF EXISTS public.hub_task_terminal_at()")
    else:
        op.execute("DROP TRIGGER IF EXISTS task_terminal_at_ai")
        op.execute("DROP TRIGGER IF EXISTS task_terminal_at_au")

    for name, table in reversed([
        ("ix_account_created_at", "account"),
        ("ix_loginsession_owner", "loginsession"),
        ("ix_task_created_at", "task"),
        ("ix_agent_last_seen", "agent"),
        ("ix_room_owner", "room"),
        ("ix_message_created_at", "message"),
        ("ix_agentmessage_created_at", "agentmessage"),
        ("ix_groupmessage_created_at", "groupmessage"),
        ("ix_chatfile_owner", "chatfile"),
        ("ix_adminevent_target", "adminevent"),
        ("ix_appeal_status_created", "appeal"),
        ("ix_notification_recipient", "notification"),
        ("ix_notification_created_at", "notification"),
        ("ix_login_event_account_time", "loginevent"),
        ("ix_login_event_time", "loginevent"),
    ]):
        op.drop_index(name, table_name=table)
    op.drop_table("notification")
    op.drop_table("loginevent")
    op.drop_column("task", "terminal_at")
    op.drop_column("loginsession", "created_at")
    op.drop_column("account", "created_at")
