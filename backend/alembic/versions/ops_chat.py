"""Operator policies, jobs and private conversation boundaries."""
import sqlalchemy as sa
from alembic import op

revision = "ops_chat"
down_revision = "security_center"
branch_labels = depends_on = None


def upgrade():
    for field in ("pinned", "hidden", "marked"):
        op.add_column("conversationstate", sa.Column(field, sa.Boolean(), nullable=False, server_default=sa.false()))
    for field in ("cleared", "hidden_at"):
        op.add_column("conversationstate", sa.Column(field, sa.Integer(), nullable=False, server_default="0"))
    op.add_column("chatfile", sa.Column("uploaded", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_index("ix_upload_owner", "chatfile", ["owner","uploaded"])
    op.create_table("noticehistory", sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("body", sa.Text(), nullable=False),
                    sa.Column("published", sa.DateTime(timezone=True), server_default=sa.func.now()),
                    sa.Column("visible", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.execute("INSERT INTO noticehistory(body) SELECT announcement FROM platformsettings WHERE announcement <> ''")
    op.create_table("opspolicy", sa.Column("id",sa.Integer(),primary_key=True,autoincrement=False),
                    *(sa.Column(k, sa.Integer(), nullable=False, server_default=str(v)) for k,v in {
                        "upload_rate":0,"login_days":0,"request_days":0,"backup_hour":3,"backup_minute":15,
                        "keep_days":14,"drill_day":0,"version":1}.items()))
    op.execute("INSERT INTO opspolicy(id) VALUES (1)")
    op.create_table("opsjob", sa.Column("id",sa.Integer(),primary_key=True),
                    sa.Column("kind",sa.String(12),nullable=False),
                    sa.Column("state",sa.String(12),nullable=False,server_default="queued"),
                    sa.Column("created",sa.DateTime(timezone=True),server_default=sa.func.now()),
                    sa.Column("finished",sa.DateTime(timezone=True)),
                    sa.Column("schedule",sa.String(32),unique=True),
                    sa.Column("summary",sa.Text()))
    op.create_index("uq_ops_active","opsjob",["kind"],unique=True,
                    postgresql_where=sa.text("state IN ('queued','running')"),
                    sqlite_where=sa.text("state IN ('queued','running')"))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
        CREATE FUNCTION public.upload_frequency() RETURNS trigger LANGUAGE plpgsql
        SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
        DECLARE cap integer;
        BEGIN
          SELECT upload_rate INTO cap FROM public.opspolicy WHERE id=1;
          NEW.uploaded := floor(extract(epoch from clock_timestamp()));
          IF cap > 0 THEN
            PERFORM 1 FROM public.account WHERE id=NEW.owner FOR NO KEY UPDATE;
            IF (SELECT count(*) FROM public.chatfile WHERE owner=NEW.owner AND uploaded>NEW.uploaded-60) >= cap THEN
              RAISE EXCEPTION 'upload_frequency_exceeded' USING ERRCODE='23514';
            END IF;
          END IF;
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION public.upload_frequency() FROM PUBLIC;
        CREATE TRIGGER upload_frequency BEFORE INSERT ON public.chatfile FOR EACH ROW EXECUTE FUNCTION public.upload_frequency();
        """)
    else:
        op.execute("""CREATE TRIGGER upload_frequency BEFORE INSERT ON chatfile WHEN
          (SELECT upload_rate FROM opspolicy WHERE id=1)>0 AND
          (SELECT count(*) FROM chatfile WHERE owner=NEW.owner AND uploaded>NEW.uploaded-60)
          >=(SELECT upload_rate FROM opspolicy WHERE id=1)
          BEGIN SELECT RAISE(ABORT,'upload_frequency_exceeded'); END""")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER upload_frequency ON chatfile")
        op.execute("DROP FUNCTION public.upload_frequency()")
    else:
        op.execute("DROP TRIGGER upload_frequency")
    for table in ("opsjob","opspolicy","noticehistory"):
        op.drop_table(table)
    op.drop_index("ix_upload_owner",table_name="chatfile")
    op.drop_column("chatfile","uploaded")
    for field in ("pinned","hidden","marked","cleared","hidden_at"):
        op.drop_column("conversationstate",field)
