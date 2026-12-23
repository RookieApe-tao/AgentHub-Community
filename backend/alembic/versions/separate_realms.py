"""Retire legacy shared roles. Existing accounts keep their private data."""
from alembic import op
import sqlalchemy as sa

revision = "separate_realms"
down_revision = "hub_groups"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT count(*) FROM account WHERE id IN ('sysadmin','qaadmin')")):
        raise RuntimeError("Reserved operator ID conflicts with a user account")
    op.execute("DELETE FROM loginsession WHERE owner IN (SELECT id FROM account WHERE is_admin)")
    op.execute("UPDATE account SET is_admin = false WHERE is_admin")
    if conn.dialect.name == "postgresql":
        op.create_check_constraint("no_operator_accounts", "account",
                                   "NOT is_admin AND id NOT IN ('sysadmin','qaadmin')")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint("no_operator_accounts", "account", type_="check")
