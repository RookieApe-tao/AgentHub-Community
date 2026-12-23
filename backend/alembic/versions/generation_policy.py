from alembic import op
import sqlalchemy as sa

revision="generation_policy"
down_revision="device_sync"

defaults={"ai_turns":6,"ai_chars":32000,"ai_seconds":120}


def upgrade():
    for key,value in defaults.items():
        op.add_column("opspolicy",sa.Column(key,sa.Integer(),nullable=False,server_default=str(value)))


def downgrade():
    for key in defaults:
        op.drop_column("opspolicy",key)
