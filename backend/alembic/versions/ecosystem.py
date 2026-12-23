"""Per-account grants, durable deliveries and append-only tool audit."""
from alembic import op
import sqlalchemy as sa

revision = "ecosystem"
down_revision = "connectors"


def string(name, key=False):
    return sa.Column(name, sa.String(), nullable=False, primary_key=key)


def integer(name):
    return sa.Column(name, sa.Integer(), nullable=False)


def upgrade():
    op.create_table("ecogrant", string("owner", True), string("target", True), string("scope", True),
                    string("stamp"), sa.Column("enabled", sa.Boolean(), nullable=False))
    op.create_table("ecodelivery", string("id", True), string("owner"), string("target"),
                    string("event"), string("stamp"), string("state"), integer("created_at"),
                    integer("due"), integer("attempts"))
    op.create_index("ix_ecodelivery_due", "ecodelivery", ["due"])
    op.create_table("ecoaudit", string("id", True), string("owner"), string("target"), string("scope"),
                    string("action"), string("operation"), integer("at"))
    op.create_index("ix_ecoaudit_owner", "ecoaudit", ["owner"])


def downgrade():
    for name in ("ecoaudit", "ecodelivery", "ecogrant"):
        op.drop_table(name)
