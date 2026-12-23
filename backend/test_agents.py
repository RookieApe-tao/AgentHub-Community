from sqlmodel import Session

import main
from agents import Agent
from models import Account
from security import digest
from test_api import clients, register  # noqa: F401


def create(owner):
    response = owner.post("agents", json={"name": "Muse"})
    assert response.is_success, response.text
    agent = response.json()["agent"]
    assert agent["active"] and agent["last_seen"] is None
    return f"agents/{agent['id']}", {"Authorization": "Bearer " + response.json()["token"]}


def test_credentials_and_ownership(clients):
    owner, other, bot = clients
    register(owner, "alice")
    register(other, "bob")
    path, headers = create(owner)
    assert other.get("agents").json() == []
    assert other.post(path + "/rotate").status_code == 404
    assert other.post(path + "/revoke").status_code == 404
    assert other.get(path + "/messages").status_code == 404
    assert bot.get("agents", headers=headers).status_code == 401
    assert owner.get("agent/inbox").status_code == 401
    with Session(main.engine) as db:
        row = db.get(Agent, path.split("/")[1])
        assert row.token_hash == digest(headers["Authorization"].split()[1])
    assert bot.get("agent/inbox", headers=headers).json() == {"items": []}
    record = owner.get("agents").json()[0]
    assert set(record) == {"id", "name", "last_seen", "active", "platform", "capabilities", "poll_seconds", "paused", "permissions", "status"}
    assert record["last_seen"]
    token = owner.post(path + "/rotate").json()["token"]
    assert bot.get("agent/inbox", headers=headers).status_code == 401
    headers = {"Authorization": "Bearer " + token}
    assert bot.get("agent/inbox", headers=headers).is_success
    assert owner.post(path + "/revoke").is_success
    assert not owner.get("agents").json()[0]["active"]
    assert bot.get("agent/inbox", headers=headers).status_code == 401
    _, headers = create(owner)
    with Session(main.engine) as db:
        db.get(Account, "alice").disabled = True
        db.commit()
    assert bot.get("agent/inbox", headers=headers).status_code == 401


def test_delivery_and_scope(clients):
    owner, other, bot = clients
    register(owner, "alice")
    register(other, "bob")
    path, headers = create(owner)
    other_path, other_headers = create(other)
    send = {"body": "你好", "client_id": "message-1"}
    url = path + "/messages"
    assert other.post(url, json=send).status_code == 404
    first = owner.post(url, json=send).json()["id"]
    assert owner.post(url, json=send).json()["id"] == first
    assert owner.post(url, json={**send, "body": "different"}).status_code == 409
    second = owner.post(url, json={**send, "client_id": "message-2"}).json()["id"]
    third = other.post(other_path + "/messages", json=send).json()["id"]
    assert bot.get("agent/inbox?limit=1", headers=headers).json()["items"][0]["id"] == first

    def ack(*ids):
        return bot.post("agent/inbox/ack", json={"event_ids": ids}, headers=headers)

    assert ack(first, third).status_code == 404
    inbox = bot.get("agent/inbox", headers=headers).json()["items"]
    assert [i["id"] for i in inbox] == [first, second]
    assert ack(first, second, second).is_success
    assert ack(first).is_success
    assert bot.get("agent/inbox", headers=headers).json()["items"] == []
    assert bot.get("agent/inbox", headers=other_headers).json()["items"][0]["id"] == third
    reply = bot.post("agent/messages", headers=headers, json=send).json()
    assert reply["sender"] == "agent"
    assert not ack(reply["id"]).is_success
    assert bot.post("agent/messages", headers=headers, json=send).json()["id"] == reply["id"]
    assert bot.post("agent/messages", headers=headers, json={**send, "sender": "user"}).status_code == 422
    assert bot.get("agent/inbox", headers=headers).json()["items"] == []
    assert [m["sender"] for m in owner.get(url).json()] == ["user", "user", "agent"]


def test_agent_card(clients):
    owner, other, bot = clients
    register(owner, "alice")
    register(other, "bob")
    path, headers = create(owner)
    card = dict(name="Today", platform="Local", capabilities="Reports", poll_seconds=600)
    assert other.post(path + "/card", json=card).status_code == 404
    assert owner.post(path + "/card", json={**card, "poll_seconds": -1}).status_code == 422
    assert owner.post(path + "/card", json=card).is_success
    assert owner.get("agents").json()[0]["poll_seconds"] == 600
    profile = bot.get("agent/profile", headers=headers).json()
    assert all(profile[k] == v for k, v in card.items())
    assert profile["sync_interval_seconds"] == 600
    assert profile["guide_update_required"] and profile["guide_url"] == "/agent/guide"
    assert bot.get("agent/guide").status_code == 401
    guide = bot.get("agent/guide", headers=headers).json()
    assert guide["version"] == profile["guide_version"]
    assert profile["id"] in guide["instructions"] and "sender_id" in guide["instructions"]
    assert headers["Authorization"].split()[-1] not in guide["instructions"]
    for version, required in [(guide["version"], False), ("old", True)]:
        status = bot.get("agent/profile", headers=headers, params={"guide_version": version}).json()
        assert status["guide_update_required"] is required
    assert bot.get("agent/discovery").status_code == 401
    response = bot.get("agent/discovery", headers=headers)
    assert response.status_code == 200 and headers["Authorization"].split()[-1] not in response.text
    catalog = response.json()
    assert catalog["version"] == profile["discovery_version"]
    entries = {(e["method"], e["path"]): e for e in catalog["endpoints"]}
    assert set(entries) == {(verb.upper(), path.removeprefix("/api/v1"))
                            for path, ops in main.app.openapi()["paths"].items()
                            if path.startswith("/api/v1/agent/") for verb in ops}
    for (method, endpoint), entry in entries.items():
        assert entry["summary"] and entry["allowed"]
        if method == "POST":
            assert entry["body"]["properties"], endpoint
    assert entries["POST", "/agent/tasks/{id}/files/{fid}"]["required_permissions"] == ["tasks", "files"]
    assert entries["GET", "/agent/inbox"]["parameters"][0]["name"] == "limit"
    assert "chat" in profile["permissions"]
    assert owner.post(path + "/card", json={**card, "poll_seconds": 0}).is_success
    updated = bot.get("agent/profile", headers=headers).json()
    assert updated["sync_interval_seconds"] == updated["poll_seconds"] == 0


def test_auth_diagnostics(clients):
    owner, _, bot = clients
    register(owner, "tester")
    path, valid = create(owner)
    for value, code in [
        ("", "AUTH_MISSING"), ("Basic test", "AUTH_SCHEME"),
        ("Bearer Bearer ah_bad", "TOKEN_FORMAT"),
        ("Bearer ah_" + "x" * 43, "TOKEN_INVALID"),
    ]:
        r = bot.get("agent/profile", headers={"Authorization": value} if value else {})
        assert r.status_code == 401 and r.headers["X-Agent-Auth"] == code
        assert r.json()["detail"].startswith(code)
        assert not value or value not in r.text
    assert bot.get("agent/profile", headers=valid).status_code == 200
    owner.post(path + "/rotate")
    assert bot.get("agent/profile", headers=valid).headers["X-Agent-Auth"] == "TOKEN_INVALID"


def test_private_inbox_context(clients):
    owner, _, bot = clients
    register(owner, "alice")
    path, token = create(owner)
    aid = path.split("/")[1]
    tid = owner.post(path + "/threads", json={"name": "work"}).json()["id"]

    def send(body, thread=tid):
        return owner.post(path + "/messages", json=dict(
            client_id=body, body=body, thread_id=thread)).json()["id"]

    first = send("first")
    assert bot.post("agent/inbox/ack", headers=token, json={"event_ids": [first]}).is_success
    assert bot.post("agent/messages", headers=token, json=dict(
        body="reply", thread_id=tid, client_id="reply")).is_success
    send("other", "")
    send("follow")
    send("future")
    rows = bot.get("agent/inbox", headers=token).json()["items"]
    assert rows[0]["context_messages"] == []
    assert [(m["sender"], m["body"]) for m in rows[1]["context_messages"]] == [
        ("user", "first"), ("agent", "reply")]
    assert owner.post("conversations/agent/" + aid, json={"action": "clear"}).is_success
    send("after")
    assert bot.get("agent/inbox", headers=token).json()["items"][-1]["context_messages"] == []
