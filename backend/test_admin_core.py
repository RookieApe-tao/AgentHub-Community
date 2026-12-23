"""Admin-core data invariants: auth evidence, nullable history and terminal timestamps."""
import importlib.util
import time
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from pwdlib import PasswordHash
from sqlalchemy import text
from sqlmodel import Session, select

import account_security
import main
from models import Account, LoginEvent, LoginSession
from test_api import clients, register
from work import Task


def events():
    with Session(main.engine) as db:
        return list(db.exec(select(LoginEvent).order_by(LoginEvent.id)).all())


def test_auth_events_timestamps_and_no_credentials(clients):
    a, b, c = clients
    register(a, "alice")
    with Session(main.engine) as db:
        account = db.get(Account, "alice")
        session = db.exec(select(LoginSession).where(LoginSession.owner == "alice")).one()
        assert account.created_at is not None and session.created_at is not None
        created = account.created_at.replace(tzinfo=UTC) if account.created_at.tzinfo is None else account.created_at
        assert abs((datetime.now(UTC) - created).total_seconds()) < 60
    rows = events()
    assert [(e.account_id, e.success, e.method, e.reason) for e in rows] == [
        ("alice", True, "register", ""),
    ]
    # No password, cookie or session digest belongs in the audit rows.
    dumped = str([e.model_dump() for e in rows])
    assert "private-passphrase" not in dumped and "digest" not in dumped and "token" not in dumped
    assert set(rows[0].model_dump()) == {"id", "account_id", "occurred_at", "success", "method", "reason", "source_ip"}

    assert b.post("login", json={"id": "alice", "password": "wrong-passphrase"}).status_code == 401
    rows = events()
    assert (rows[-1].account_id, rows[-1].success, rows[-1].method, rows[-1].reason) == (
        "alice", False, "password", "invalid_credentials")
    assert len(rows) == 2

    assert b.post("login", json={"id": "alice", "password": "private-passphrase"}).is_success
    rows = events()
    assert (rows[-1].account_id, rows[-1].success, rows[-1].method, rows[-1].reason) == (
        "alice", True, "password", "")
    assert len(rows) == 3
    with Session(main.engine) as db:
        assert len(db.exec(select(LoginSession).where(LoginSession.owner == "alice")).all()) == 2

    with Session(main.engine) as db:
        account = db.get(Account, "alice")
        account.disabled = True
        db.add(account)
        db.commit()
    assert c.post("login", json={"id": "alice", "password": "private-passphrase"}).status_code == 403
    rows = events()
    assert (rows[-1].account_id, rows[-1].success, rows[-1].reason) == ("alice", False, "disabled")
    assert c.post("login", json={"id": "ghost", "password": "wrong-passphrase"}).status_code == 401
    rows = events()
    assert (rows[-1].account_id, rows[-1].success, rows[-1].reason) == ("ghost", False, "invalid_credentials")
    assert all("private-passphrase" not in str(e.model_dump()) for e in rows)


def test_legacy_columns_are_unknown_not_backfilled(clients):
    with main.engine.begin() as con:
        con.execute(text("INSERT INTO account (id, name, is_admin, disabled, allow_requests, password_hash, created_at) "
                         "VALUES ('legacy', 'Legacy', 0, 0, 1, 'x', NULL)"))
    with Session(main.engine) as db:
        legacy = db.get(Account, "legacy")
        assert legacy is not None and legacy.created_at is None
        events_before = len(events())
        assert legacy.created_at is None and len(events()) == events_before


def test_task_terminal_timestamp_trigger_transitions(clients):
    register(clients[0], "alice")
    with Session(main.engine) as db:
        row = Task(owner="alice", agent_id="agent-1", title="T", body="", client_id="c1")
        db.add(row)
        db.commit()
        tid = row.id

    def terminal(task_id):
        with main.engine.connect() as con:
            return con.execute(text("SELECT terminal_at FROM task WHERE id=:id"), {"id": task_id}).scalar()

    def set_status(task_id, value):
        with Session(main.engine) as db:
            row = db.get(Task, task_id)
            row.status = value
            db.add(row)
            db.commit()

    assert terminal(tid) is None  # pending
    set_status(tid, "running")
    assert terminal(tid) is None
    set_status(tid, "done")
    first = terminal(tid)
    assert first is not None and abs(int(time.time()) - first) < 60
    with Session(main.engine) as db:
        row = db.get(Task, tid)
        row.title = "renamed"
        db.add(row)
        db.commit()
    assert terminal(tid) == first  # title changes do not rewrite terminal time
    set_status(tid, "failed")
    assert terminal(tid) == first  # terminal to terminal keeps the first completion time
    set_status(tid, "pending")
    assert terminal(tid) is None  # reopening clears the terminal state
    set_status(tid, "done")
    reopened = terminal(tid)
    assert reopened is not None and reopened >= first

    with Session(main.engine) as db:
        created_done = Task(owner="alice", agent_id="agent-1", title="D", body="", client_id="c2", status="failed")
        db.add(created_done)
        db.commit()
        cid = created_done.id
    assert terminal(cid) is not None  # inserting a terminal row stamps it
    # Pre-migration terminal rows have NULL terminal_at and must stay unknown.
    with main.engine.begin() as con:
        con.execute(text("UPDATE task SET terminal_at=NULL WHERE id=:id"), {"id": cid})
    set_status(cid, "done")
    assert terminal(cid) is None


def test_record_login_event_never_breaks_auth_on_failure():
    class BrokenSession:
        def add(self, _row):
            raise RuntimeError("audit store unavailable")
        def rollback(self):
            pass
    assert account_security.record_login_event(BrokenSession(), "alice", False, reason="invalid_credentials") is False


def test_admin_filter_helpers_and_pager(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ADMIN_ID", "qaadmin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", PasswordHash.recommended().hash("AdminCoreTest!Pass"))
    path = Path(__file__).resolve().parent.parent / "admin" / "main.py"
    spec = importlib.util.spec_from_file_location("agenthub_admin_main_test", path)
    admin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(admin)
    assert admin.like_pattern("50%_a\\b") == "%50\\%\\_a\\\\b%"
    assert admin.like_pattern("' OR 1=1 --") == "%' OR 1=1 --%"
    assert admin.searchable("  abc  ") == "abc"
    for bad in ("x" * 65, "bad\x00text", "bad\ntext"):
        try:
            admin.searchable(bad)
        except HTTPException as exc:
            assert exc.status_code == 422
        else:
            raise AssertionError("invalid filter text accepted")
    assert admin.paged([1, 2], 2, 2, 5) == {"items": [1, 2], "page": 2, "size": 2, "total": 5, "pages": 3}
    assert admin.paged([], 1, 15, 0)["pages"] == 0
