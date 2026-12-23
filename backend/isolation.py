"""Transaction-local PostgreSQL identity. Do not use connection-level SET."""
from sqlalchemy import event, text
from sqlalchemy.orm import Session

def apply(connection, identity):
    if connection.dialect.name == "postgresql":
        connection.execute(text("""
            SELECT set_config('hub.uid', :uid, true),
                   set_config('hub.bot', :bot, true),
                   set_config('hub.auth', :auth, true)
        """), identity)


@event.listens_for(Session, "after_begin")
def bind_identity(session, transaction, connection):
    if "identity" in session.info:
        apply(connection, session.info["identity"])


def identify(db, uid="", bot="", auth=""):
    if db.get_bind().dialect.name != "postgresql":
        return
    db.info["identity"] = dict(uid=uid, bot=bot, auth=auth)
    if db.in_transaction():
        apply(db.connection(), db.info["identity"])
