"""Keep the rate counter independent of attachment cleanup."""
from alembic import op
import sqlalchemy as sa

revision = "upload_window"
down_revision = "personal"


def upgrade():
    op.create_table("uploadwindow", sa.Column("owner", sa.String(), nullable=False),
                    sa.Column("uploaded", sa.BigInteger(), nullable=False))
    op.create_index("ix_uploadwindow_time", "uploadwindow", ["uploaded"])
    op.execute("INSERT INTO uploadwindow SELECT owner,uploaded FROM chatfile WHERE uploaded > " +
               ("extract(epoch from now())-60" if op.get_bind().dialect.name == "postgresql"
                else "unixepoch()-60"))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
        CREATE FUNCTION public.count_upload() RETURNS trigger LANGUAGE plpgsql
        SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
        DECLARE cap integer;
        BEGIN
          SELECT upload_rate INTO cap FROM public.opspolicy WHERE id=1;
          DELETE FROM public.uploadwindow WHERE uploaded<=NEW.uploaded-60;
          IF cap>0 AND (SELECT count(*) FROM public.uploadwindow
              WHERE owner=NEW.owner AND uploaded>NEW.uploaded-60)>=cap THEN
            RAISE EXCEPTION 'upload_frequency_exceeded' USING ERRCODE='23514';
          END IF;
          INSERT INTO public.uploadwindow VALUES (NEW.owner, NEW.uploaded);
          RETURN NEW;
        END $$;
        REVOKE ALL ON FUNCTION public.count_upload() FROM PUBLIC;
        CREATE TRIGGER count_upload AFTER INSERT ON public.chatfile
          FOR EACH ROW EXECUTE FUNCTION public.count_upload();
        """)
    else:
        op.execute("""CREATE TRIGGER count_upload AFTER INSERT ON chatfile BEGIN
          DELETE FROM uploadwindow WHERE uploaded<=NEW.uploaded-60;
          SELECT RAISE(ABORT,'upload_frequency_exceeded') WHERE
            (SELECT upload_rate FROM opspolicy WHERE id=1)>0 AND
            (SELECT count(*) FROM uploadwindow WHERE owner=NEW.owner AND uploaded>NEW.uploaded-60)
            >=(SELECT upload_rate FROM opspolicy WHERE id=1);
          INSERT INTO uploadwindow VALUES (NEW.owner, NEW.uploaded);
        END""")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER count_upload ON public.chatfile")
        op.execute("DROP FUNCTION public.count_upload()")
    else:
        op.execute("DROP TRIGGER count_upload")
    op.drop_table("uploadwindow")
