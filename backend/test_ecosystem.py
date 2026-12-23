"""No real endpoints, secrets or external accounts required."""
import json
import pytest
from sqlmodel import Session
import main
import ecosystem as eco
import eco_transport as transport
from test_api import clients  # noqa: F401
from test_work import setup, post


@pytest.fixture
def connected(clients, monkeypatch):
    user, bot, other, task = setup(clients)
    agent = user.get(task).json()["agent_id"]
    endpoints = {
        "docs": dict(kind="mcp", mode="read", tool="lookup", url="https://example.invalid/mcp"),
        "publish": dict(kind="mcp", tool="post", stop_tool="cancel", url="https://example.invalid/mcp"),
        "hook": dict(kind="webhook", url="https://example.invalid/test", secret="test-credential", ops=True),
    }
    monkeypatch.setenv("HUB_ECOSYSTEM", json.dumps(dict(owners=dict(alice=endpoints))))
    assert other.get("ecosystem").json()["targets"] == []
    assert other.post("ecosystem/grant", json=dict(target="docs", scope=agent, enabled=True)).status_code == 404
    return user, bot, "agent/" + task, agent


def test_grants(connected, monkeypatch):
    user, bot, path, agent = connected
    lease = post(bot, path+"/claim", client_id="first")["lease_id"]
    params = dict(target="docs", arguments={"q": "demo"}, lease_id=lease)
    def invoke():
        return bot.post(path+"/tool", json=params)
    assert invoke().status_code == 403
    monkeypatch.setattr(transport, "call", lambda *args: ["ok"])
    post(user, "ecosystem/grant", target="docs", scope=agent, enabled=True)
    assert invoke().json()["content"] == ["ok"]
    post(user, "ecosystem/stop")
    assert invoke().status_code == 403
    post(user, "ecosystem/resume")
    post(user, "ecosystem/grant", target="docs", scope=agent, enabled=False)
    assert invoke().status_code == 403
    assert "test-credential" not in user.get("ecosystem").text


def test_once(connected, monkeypatch):
    user, bot, path, agent = connected
    lease = post(bot, path+"/claim", client_id="first")["lease_id"]
    post(user, "ecosystem/grant", target="publish", scope=agent, enabled=True)
    post(user, "ecosystem/grant", target="hook", scope="approval", enabled=True)
    action = dict(type="mcp", target="publish", tool="post", arguments=dict(id=1))
    event = dict(kind="need_approval", action=action, message="发布", lease_id=lease, client_id="ask")
    approval = post(bot, path+"/events", **event)["approval_id"]
    post(bot, path+"/events", **event)
    assert len(user.get("ecosystem").json()["history"]) == 1
    post(user, f"approvals/{approval}/approve")
    lease = post(bot, path+"/claim", client_id="second")["lease_id"]
    params = dict(target="publish", arguments={"id": 1}, lease_id=lease)
    assert bot.post(f"agent/approvals/{approval}/consume", json=dict(
        lease_id=lease, client_id="generic", action=action)).status_code == 409
    assert bot.post(path+"/tool", json={**params, "arguments": {}}).status_code == 409
    calls = []
    def uncertain(*args):
        calls.append(args)
        raise TimeoutError("test-credential")
    monkeypatch.setattr(transport, "call", uncertain)
    result = bot.post(path+"/tool", json=params)
    assert result.status_code == 502 and "test-credential" not in result.text
    assert bot.post(path+"/tool", json=params).status_code == 409
    assert len(calls) == 1 and calls[0][-1] == approval
    assert user.post("ecosystem/stop/"+approval).status_code == 409
    post(user, "ecosystem/stop")
    assert not post(user, "ecosystem/stop/"+approval)["confirmed"]
    monkeypatch.setattr(transport, "call", lambda *args, cancel: cancel)
    assert post(user, "ecosystem/stop/"+approval)["confirmed"]
    assert user.post("ecosystem/stop/"+approval).status_code == 409


def test_queue(connected, monkeypatch):
    user, bot, path, agent = connected
    lease = post(bot, path+"/claim", client_id="first")["lease_id"]
    for scope in ("failed", "ops"):
        post(user, "ecosystem/grant", target="hook", scope=scope, enabled=True)
    post(bot, path+"/events", kind="failed", message="secret text", lease_id=lease, client_id="finish")
    deliveries = []
    def mock(url, payload, headers):
        assert b"secret text" not in payload
        assert headers["X-Hub-Signature"]
        deliveries.append(headers["Idempotency-Key"])
        if len(deliveries) == 1:
            raise TimeoutError()
    cfg = transport.config()
    monkeypatch.setattr(transport, "post", mock)
    eco.deliver(main.engine, "alice", cfg)
    assert user.get("ecosystem").json()["history"][0]["state"] == "retry"
    with Session(main.engine) as db:
        db.get(eco.EcoDelivery, deliveries[0]).due = 0
        db.commit()
    eco.deliver(main.engine, "alice", cfg)
    eco.deliver(main.engine, "alice", cfg, ["ops.disk"])
    eco.deliver(main.engine, "alice", cfg, ["ops.disk"])
    assert len(deliveries) == 3 and deliveries[0] == deliveries[1] != deliveries[2]
    assert all(d["state"] == "sent" for d in user.get("ecosystem").json()["history"])


def test_alerts(clients, tmp_path):
    cfg = transport.config()
    path = tmp_path / "snapshot.json"
    assert eco.alerts(main.engine, cfg, path) == ["ops.stale"]
    data = dict(cpu=90, memory=100, available=9, disk=100, free=10, latest=0, at=eco.work.now())
    path.write_text(json.dumps(data))
    assert set(eco.alerts(main.engine, cfg, path)) == {"ops.cpu", "ops.memory", "ops.disk", "ops.backup"}
    path.write_text(json.dumps({**data, "at":0}))
    assert eco.alerts(main.engine, cfg, path) == ["ops.stale"]
    path.write_text(json.dumps({**data, "cpu":5, "available":90, "free":70, "latest":data["at"]}))
    assert not eco.alerts(main.engine, cfg, path)


def test_adapters(monkeypatch):
    seen = []
    def mock(url, payload, headers=None):
        p = json.loads(payload)
        seen.append((url, p, dict(headers or {})))
        if "method" in p:
            result = dict(protocolVersion="2025-06-18", capabilities={"tools": {}}) if p.get("id")==1 else dict(
                content=[dict(type="text", text="demo")])
            return {"jsonrpc":"2.0", "id":p.get("id"), "result":result}, {"Mcp-Session-Id":"session"}
        return {"errcode":0, "access_token":"token", "id":"result"}, {}
    monkeypatch.setattr(transport, "post", mock)
    e = transport.Endpoint(kind="mcp", url="https://example.invalid", tool="query", mode="read")
    assert transport.call(e, {}, "abc") == ["demo"]
    assert seen[-1][2]["Mcp-Session-Id"] == "session"
    d = eco.EcoDelivery(event="approval", id="abc", owner="alice", target="hook", stamp="test")
    transport.notify(transport.Endpoint(kind="wecom", secret="demo"), d)
    transport.notify(transport.Endpoint(kind="qq", app_id="123", secret="demo", channel="456"), d)
    assert seen[-1][2]["Authorization"] == "QQBot token"
    with pytest.raises(ValueError):
        transport.Endpoint(kind="webhook", url="http://localhost")
