"""Owner-scoped message reports and literal moderation rules."""
from alembic import op
import sqlalchemy as sa

revision = "content_review"
down_revision = "site_identity"
branch_labels = depends_on = None


def upgrade():
    op.create_table("contentreport",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("owner", sa.String, sa.ForeignKey("account.id"), nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("peer", sa.String, nullable=False),
        sa.Column("message_id", sa.Integer, nullable=False),
        sa.Column("author", sa.String, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String),
        sa.Column("reply", sa.String),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("owner", "kind", "message_id"))
    op.create_index("ix_report_status", "contentreport", ["status", "id"])
    op.create_table("contentrule",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("phrase", sa.String, nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean, nullable=False))


def downgrade():
    op.drop_table("contentrule")
    op.drop_table("contentreport")
