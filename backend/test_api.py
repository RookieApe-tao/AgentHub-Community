"""Self-contained API tests. Never touch DATABASE_URL or a developer database."""
from contextlib import ExitStack

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlmodel import create_engine

import main


@pytest.fixture
def clients(monkeypatch, tmp_path):
    # Each fixture represents a fresh server. Preserve quotas within each test.
    monkeypatch.setattr(main.security_api, "limits", main.security_api.RateLimits())
    url = f"sqlite:///{tmp_path.as_posix()}/test.db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("AUTO_CREATE_TABLES", "0")
    monkeypatch.setattr(main, "engine", create_engine(url))
    command.upgrade(Config("alembic.ini"), "head")
    with ExitStack() as stack:
        yield [stack.enter_context(TestClient(
            main.app, base_url="https://testserver/api/v1/"
        )) for _ in range(3)]


def register(client, user):
    identity = {"id": user, "name": user.title()}
    result = client.post("register", json={**identity, "password": "private-passphrase", "confirm_password": "private-passphrase"})
    assert result.status_code == 200, result.text
    assert result.json() == identity
    assert "HttpOnly" in result.headers["set-cookie"]
    return identity


def test_session(clients):
    a, b, _ = clients
    assert a.get("me").status_code == 401
    identity = register(a, "alice")
    assert a.get("me").json() == identity
    assert b.get("users/alice").status_code == 401
    password = {"id": "alice", "password": "private-passphrase"}
    assert b.post("register", json={**password, "name": "another", "confirm_password": password["password"]}).status_code == 409
    assert b.post("login", json={**password, "password": "incorrect"}).status_code == 401
    cookie = a.cookies[main.COOKIE]
    assert a.post("logout").is_success
    assert a.get("me", headers={"Cookie": f"{main.COOKIE}={cookie}"}).status_code == 401
    assert b.post("login", json=password).json() == identity


def test_relationships(clients):
    a, b, c = clients
    alice = register(a, "alice")
    bob = register(b, "bob")
    register(c, "carol")
    assert b.get("users/alice").json() == alice
    assert b.get("users/ali").status_code == 404
    req = {"action": "request", "note": "你好"}
    assert a.post("friends/alice", json=req).status_code == 400
    assert a.post("friends/bob", json=req).is_success
    assert b.post("friends/alice", json=req).status_code == 409
    assert a.get("friends").json() == [{"user": bob, "status": "outgoing", "note": "你好"}]
    assert b.get("friends").json() == [{"user": alice, "status": "incoming", "note": "你好"}]
    assert c.get("friends").json() == []
    assert a.post("friends/bob", json={"action": "accept"}).status_code == 403
    assert b.post("friends/alice", json={"action": "withdraw"}).status_code == 403
    assert a.get("messages/bob").status_code == 403
    assert a.post("friends/bob", json={"action": "withdraw"}).is_success
    assert b.get("friends").json() == []
    assert a.post("friends/bob", json=req).is_success
    assert b.post("friends/alice", json={"action": "reject"}).is_success
    assert a.get("friends").json() == []


def test_message_boundaries_and_retries(clients):
    a, b, c = clients
    register(a, "alice")
    register(b, "bob")
    register(c, "carol")
    for sender, target in ((a, "alice"), (c, "carol")):
        assert sender.post("friends/bob", json={"action": "request"}).is_success
        assert b.post(f"friends/{target}", json={"action": "accept"}).is_success
    data = {"body": "hello", "client_id": "id-1"}
    assert c.post("messages/alice", json=data).status_code == 403
    assert c.post("messages/bob", json={**data, "sender": "alice"}).status_code == 422
    original = a.post("messages/bob", json=data).json()
    assert original["sender"] == "alice"
    assert original["id"] == a.post("messages/bob", json=data).json()["id"]
    assert a.post("messages/bob", json={**data, "body": "changed"}).status_code == 409
    assert c.get("messages/bob").json() == []
    assert c.get("messages/alice").status_code == 403
    assert c.post("messages/bob", json=data).is_success
    assert b.get("messages/alice").json()[0]["id"] == original["id"]
    assert b.post("messages/alice", json=data).is_success
    assert [m["sender"] for m in a.get("messages/bob").json()] == ["alice", "bob"]


def test_separate_realms(clients):
    user, second, _ = clients
    fields = dict(id="alice", name="Alice", password="private-passphrase")
    assert user.post("register", json=fields).status_code == 422
    fields["confirm_password"] = "incorrect-password"
    assert user.post("register", json=fields).status_code == 422
    fields["confirm_password"] = fields["password"]
    for reserved in ("momo", "sysadmin", "qaadmin"):
        assert user.post("register", json={**fields, "id": reserved}).status_code == 409
    assert user.post("register", json={**fields, "is_admin": True}).status_code == 422
    assert user.post("register", json=fields).is_success
    assert user.get("admin/users").status_code == 404
    assert user.get("admin/events").status_code == 404
    assert second.post("login", json={"id":"alice","password":fields["password"]}).is_success
    change = {"old_password": fields["password"], "new_password": "new-test-phrase"}
    assert user.post("password", json=change).is_success
    assert second.get("me").status_code == 401
    assert user.get("me").is_success


def test_appeal_without_login(clients):
    user, stranger, _ = clients
    register(user, "alice")
    register(stranger, "bob")
    auth = {"id": "alice", "password": "private-passphrase"}
    body = {**auth, "body": "请帮我复核本次账号封停的具体原因。"}
    assert user.post("appeals", json=body).status_code == 403
    with main.Session(main.engine) as db:
        db.get(main.Account, "alice").disabled = True
        db.commit()
    user.cookies.clear()
    assert user.post("login", json=auth).status_code == 403
    assert stranger.post("appeals/status", json={**auth,"password":"invalid-password"}).status_code == 401
    assert user.post("appeals", json={**body, "status":"approved"}).status_code == 422
    result = user.post("appeals", json=body)
    assert result.json()["appeals"][0]["status"] == "pending"
    assert "set-cookie" not in result.headers
    assert user.post("appeals", json=body).status_code == 409
    assert user.get("me").status_code == 401
    assert stranger.post("appeals/status", json={**auth, "id":"bob"}).json()["appeals"] == []


def test_maintenance_preserves_sessions_and_blocks_business(clients):
    from sqlalchemy import text
    owner, other, bot = clients
    register(owner, "alice")
    register(other, "bob")
    token = owner.post("agents", json={"name":"QA"}).json()["token"]
    headers = {"Authorization": "Bearer " + token}
    with main.engine.begin() as con:
        con.execute(text("UPDATE platformsettings SET maintenance=TRUE, maintenance_message='upgrade'"))
    for response in (owner.get("me"), bot.get("agent/inbox", headers=headers),
                     owner.post("agents", json={"name":"blocked"}), bot.post("login", json={})):
        assert response.status_code == 503
        assert response.headers["retry-after"] == "30" and response.json()["detail"] == "upgrade"
    assert other.post("logout").is_success
    assert bot.get("branding").json()["maintenance_message"] == "upgrade"
    assert bot.get("health").is_success and bot.get("site").is_success
    with main.engine.begin() as con:
        con.execute(text("UPDATE platformsettings SET maintenance=FALSE"))
    assert owner.get("me").is_success and other.get("me").status_code == 401
    assert len(owner.get("agents").json()) == 1
    assert bot.get("agent/inbox", headers=headers).is_success
    assert not bot.get("branding").json()["maintenance_message"]
