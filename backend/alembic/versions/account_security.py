"""Single-use recovery and browser notifications."""
from alembic import op
import sqlalchemy as sa

revision = "account_security"
down_revision = "messaging_extra"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("recoverycode",
        sa.Column("owner", sa.String(), sa.ForeignKey("account.id"), primary_key=True),
        sa.Column("digest", sa.String(), nullable=False))
    op.create_table("pushsubscription",
        sa.Column("session_digest", sa.String(), sa.ForeignKey("loginsession.digest", ondelete="CASCADE"), primary_key=True),
        sa.Column("owner", sa.String(), sa.ForeignKey("account.id"), nullable=False),
        sa.Column("endpoint", sa.String(), nullable=False, unique=True),
        sa.Column("p256dh", sa.String(), nullable=False),
        sa.Column("auth", sa.String(), nullable=False),
        sa.Column("pending", sa.Boolean(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt", sa.Integer(), nullable=False))
    op.create_index("ix_pushsubscription_owner", "pushsubscription", ["owner"])


def downgrade():
    op.drop_table("pushsubscription")
    op.drop_table("recoverycode")
