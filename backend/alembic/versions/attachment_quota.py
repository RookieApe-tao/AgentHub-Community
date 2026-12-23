"""Enforce shared attachment limits even when the caller sees only one conversation."""
import sqlalchemy as sa
from alembic import op

revision = "attachment_quota"
down_revision = "admin_insights"
branch_labels = depends_on = None


def upgrade():
    op.add_column("account", sa.Column("quota_mib", sa.Integer(), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION public.check_attachment_quota() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            DECLARE cap bigint;
            BEGIN
                -- Serialize independent upload workers and operator quota changes.
                SELECT quota_mib::bigint * 1048576 INTO cap
                FROM public.account WHERE id = NEW.owner FOR NO KEY UPDATE;
                IF cap IS NOT NULL AND octet_length(NEW.content) +
                    (SELECT coalesce(sum(octet_length(content)),0) FROM public.chatfile
                     WHERE owner = NEW.owner) > cap THEN
                    RAISE EXCEPTION 'attachment_quota_exceeded' USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END $$;
            REVOKE ALL ON FUNCTION public.check_attachment_quota() FROM PUBLIC;
            CREATE TRIGGER attachment_quota BEFORE INSERT ON public.chatfile
                FOR EACH ROW EXECUTE FUNCTION public.check_attachment_quota();
        """)
    else:
        op.execute("""
            CREATE TRIGGER attachment_quota BEFORE INSERT ON chatfile
            WHEN length(NEW.content) +
                 (SELECT coalesce(sum(length(content)),0) FROM chatfile WHERE owner=NEW.owner)
                 > (SELECT quota_mib * 1048576 FROM account WHERE id=NEW.owner)
            BEGIN SELECT RAISE(ABORT,'attachment_quota_exceeded'); END
        """)


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER attachment_quota ON public.chatfile")
        op.execute("DROP FUNCTION public.check_attachment_quota()")
    else:
        op.execute("DROP TRIGGER attachment_quota")
    op.drop_column("account", "quota_mib")
