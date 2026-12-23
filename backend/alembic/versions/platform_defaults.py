"""Live platform defaults. NULL inherits, -1 explicitly exempts one account."""
import sqlalchemy as sa
from alembic import op

revision = "platform_defaults"
down_revision = "attachment_quota"
branch_labels = depends_on = None

defaults = {"upload_kib": 512, "cpu_warn": 90, "memory_warn": 90, "disk_warn": 85,
            "backup_hours": 26, "policy_version": 1}


def install_trigger(inherit):
    limit = "quota_mib"
    if inherit:
        limit = "nullif(coalesce(quota_mib, (SELECT default_quota_mib FROM public.platformsettings WHERE id=1)), -1)"
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"""
            CREATE OR REPLACE FUNCTION public.check_attachment_quota() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            DECLARE cap bigint;
            BEGIN
                SELECT {limit}::bigint * 1048576 INTO cap
                FROM public.account WHERE id = NEW.owner FOR NO KEY UPDATE;
                IF cap IS NOT NULL AND octet_length(NEW.content) +
                    (SELECT coalesce(sum(octet_length(content)),0) FROM public.chatfile
                     WHERE owner = NEW.owner) > cap THEN
                    RAISE EXCEPTION 'attachment_quota_exceeded' USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END $$;
        """)
    else:
        op.execute("DROP TRIGGER attachment_quota")
        op.execute(f"""
            CREATE TRIGGER attachment_quota BEFORE INSERT ON chatfile
            WHEN length(NEW.content) +
                 (SELECT coalesce(sum(length(content)),0) FROM chatfile WHERE owner=NEW.owner)
                 > (SELECT {limit.replace('public.', '')} * 1048576 FROM account WHERE id=NEW.owner)
            BEGIN SELECT RAISE(ABORT,'attachment_quota_exceeded'); END
        """)


def upgrade():
    op.add_column("platformsettings", sa.Column("default_quota_mib", sa.Integer()))
    for name, value in defaults.items():
        op.add_column("platformsettings", sa.Column(name, sa.Integer(), nullable=False, server_default=str(value)))
    install_trigger(True)


def downgrade():
    install_trigger(False)
    op.execute("UPDATE account SET quota_mib=NULL WHERE quota_mib=-1")
    for name in [*defaults, "default_quota_mib"]:
        op.drop_column("platformsettings", name)
