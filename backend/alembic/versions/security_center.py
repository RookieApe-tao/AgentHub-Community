"""Login evidence, user-plane address blocks and independent operator factor state."""
import sqlalchemy as sa
from alembic import op

revision = "security_center"
down_revision = "content_review"
branch_labels = depends_on = None


def upgrade():
    op.add_column("loginevent", sa.Column("source_ip", sa.String(45)))
    for name, value in (("login_limit",12), ("failure_alert",5)):
        op.add_column("platformsettings", sa.Column(name, sa.Integer, nullable=False, server_default=str(value)))
    op.create_table("ipblock", sa.Column("address", sa.String(45), primary_key=True),
                    sa.Column("reason", sa.String(120), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("adminfactor", sa.Column("id",sa.Integer,primary_key=True,autoincrement=False),
                    sa.Column("key_id",sa.String(32)), sa.Column("last_step",sa.BigInteger),
                    sa.Column("recovery_digest",sa.String(64)))
    op.execute("INSERT INTO adminfactor(id) VALUES(1)")


def downgrade():
    op.drop_table("adminfactor")
    op.drop_table("ipblock")
    op.drop_column("platformsettings","failure_alert")
    op.drop_column("platformsettings","login_limit")
    op.drop_column("loginevent","source_ip")
