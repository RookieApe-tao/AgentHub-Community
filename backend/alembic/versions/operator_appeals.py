"""Add private appeals and reserve the independent operator identity."""
from alembic import op
import sqlalchemy as sa

revision = "operator_appeals"
down_revision = "separate_realms"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT count(*) FROM account WHERE id='momo'")):
        raise RuntimeError("Existing user conflicts with reserved operator ID")
    if conn.dialect.name == "postgresql":
        op.create_check_constraint("operator_id_reserved", "account", "id <> 'momo'")
    op.create_table("appeal",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("account.id"), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("reply", sa.String(), nullable=False),
        sa.Column("actor", sa.String()))
    op.create_index("ix_appeal_user_id", "appeal", ["user_id"])


def downgrade():
    op.drop_table("appeal")
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint("operator_id_reserved", "account", type_="check")
