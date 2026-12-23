"""User read positions, conversation preferences, saved messages and downloads."""
from alembic import op
import sqlalchemy as sa

revision = "messaging_extra"
down_revision = "agent_cards"
branch_labels = None
depends_on = None


def scope():
    return [
        sa.Column("owner",sa.String(),sa.ForeignKey("account.id"),primary_key=True),
        sa.Column("kind",sa.String(),primary_key=True),
        sa.Column("peer",sa.String(),primary_key=True),
    ]


def upgrade():
    op.create_table("conversationstate", *scope(),
        sa.Column("read_id",sa.Integer(),nullable=False),
        sa.Column("muted",sa.Boolean(),nullable=False))
    op.create_table("messagefavorite", *scope(),
        sa.Column("message_id",sa.Integer(),primary_key=True))
    op.create_table("chatfile",
        sa.Column("id",sa.String(),primary_key=True),
        sa.Column("owner",sa.String(),sa.ForeignKey("account.id"),nullable=False),
        sa.Column("kind",sa.String(),nullable=False),
        sa.Column("peer",sa.String(),nullable=False),
        sa.Column("name",sa.String(),nullable=False),
        sa.Column("message_id",sa.Integer(),nullable=False),
        sa.Column("content",sa.LargeBinary(),nullable=False),
        sa.Column("client_id",sa.String(),nullable=False),
        sa.UniqueConstraint("owner","client_id"))


def downgrade():
    for table in ["chatfile","messagefavorite","conversationstate"]:
        op.drop_table(table)
