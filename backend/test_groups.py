import groups
from test_agents import create
from test_api import clients, register  # noqa: F401


def setup_room(clients):
    a, b, bot = clients
    register(a, "alice")
    register(b, "bob")
    assert a.post("friends/bob", json={"action": "request"}).is_success
    assert b.post("friends/alice", json={"action": "accept"}).is_success
    first, ha = create(a)
    second, hb = create(b)
    x, y = first.split("/")[1], second.split("/")[1]
    r = a.post("groups", json={"name": "项目", "user_ids": ["bob"], "agent_ids": [x]})
    assert r.is_success, r.text
    return "groups/" + r.json()["id"], x, y, ha, hb


def test_mixed_group(clients):
    a, b, bot = clients
    url, x, y, ha, hb = setup_room(clients)
    assert b.get(url).status_code == 403
    assert b.get("groups").json()[0]["status"] == "invited"
    assert a.post(url + "/members", json={"agent_ids": [y]}).status_code == 403
    msg = {"body": "历史", "client_id": "c1", "agent_ids": [x]}
    assert a.post(url + "/messages", json=msg).is_success
    assert a.post(url + "/messages", json=msg).is_success
    assert b.post(url + "/accept").is_success
    assert b.get(url).json()["messages"] == []
    assert bot.get("agent/groups/inbox", headers=hb).json()["items"] == []
    items = bot.get("agent/groups/inbox", headers=ha).json()["items"]
    assert len(items) == 1 and items[0]["kind"] == "mention"
    assert items[0]["reply_by"] is None
    payload = {"body": "收到", "request_id": items[0]["id"], "client_id": "r1"}
    assert bot.post("agent/groups/reply", headers=hb, json=payload).status_code == 404
    assert bot.post("agent/groups/reply", headers=ha, json=payload).is_success
    assert bot.post("agent/groups/reply", headers=ha, json=payload).is_success
    assert len(a.get(url).json()["messages"]) == 2
    assert b.post(url + "/members", json={"agent_ids": [y]}).is_success
    assert a.post(url + "/messages", json={**msg, "client_id": "c2", "agent_ids": [y]}).is_success
    assert b.post(url + "/leave").is_success
    assert b.get(url).status_code == 403
    assert a.post(url + "/members", json={"user_ids": ["bob"]}).is_success
    assert b.post(url + "/accept").is_success
    assert b.get(url).json()["messages"] == []
    assert b.post(url + "/members", json={"agent_ids": [y]}).is_success
    assert bot.get("agent/groups/inbox", headers=hb).json()["items"] == []


def test_authenticated_sender_and_people(clients):
    a, b, bot = clients
    url, x, _, ha, _ = setup_room(clients)
    msg = dict(body="I am alice", client_id="mixed", agent_ids=[x], user_ids=["bob"])
    assert a.post(url + "/messages", json=msg).status_code == 403
    assert b.post(url + "/accept").is_success
    assert b.post(url + "/messages", json={**msg, "sender_id": "alice"}).status_code == 422
    assert a.post(url + "/messages", json=msg).json()["user_ids"] == ["bob"]
    assert a.post(url + "/messages", json={**msg, "user_ids": []}).status_code == 409
    assert b.post(url + "/messages", json={**msg, "user_ids": ["alice"]}).is_success
    assert b.post(url + "/messages", json={**msg, "client_id": "only", "agent_ids": []}).is_success
    assert bot.get("agent/profile", headers=ha).json()["owner_id"] == "alice"
    items = bot.get("agent/groups/inbox", headers=ha).json()["items"]
    assert sorted((m["sender_type"], m["sender_id"], m["sender_name"]) for m in items) == [
        ("user", "alice", "Alice"), ("user", "bob", "Bob")]


def test_discussion(clients, monkeypatch):
    a, b, bot = clients
    url, x, y, ha, hb = setup_room(clients)
    assert b.post(url + "/accept").is_success
    assert b.post(url + "/members", json={"agent_ids": [y]}).is_success
    topic = {"topic": "部署", "agent_ids": [x, y], "leader_id": x, "minutes": 10, "rounds": 2}

    def poll(headers):
        return bot.get("agent/groups/inbox", headers=headers).json()["items"]

    def begin():
        d = a.post(url + "/discussions", json=topic).json()
        link = url + "/discussions/" + d["id"]
        assert d["status"] == "pending" and not poll(ha)
        assert a.post(link + "/confirm").json()["status"] == "pending"
        assert not poll(ha) and not poll(hb)
        assert b.post(link + "/confirm").json()["status"] == "running"
        return link

    def respond(headers, req):
        return bot.post("agent/groups/reply", headers=headers, json={
            "body": "意见", "request_id": req["id"], "client_id": req["id"],
        })

    begin()
    for i in (1, 2):
        first = poll(ha)[0]
        assert first["sender_id"] == "alice" and first["sender_type"] == "user"
        assert first["reply_by"] > 0
        assert first["round"] == i and len(first["context"]) == (i-1)*2
        assert respond(ha, first).is_success
        assert not poll(ha)
        assert respond(hb, poll(hb)[0]).is_success
    summary = poll(ha)[0]
    assert {m["sender_id"] for m in summary["context_messages"]} == {x, y}
    assert all(m["sender_type"] == "agent" for m in summary["context_messages"])
    assert summary["kind"] == "summary" and len(summary["context"]) == 4
    assert respond(ha, summary).is_success
    assert a.get(url).json()["discussion"]["status"] == "done"
    link = begin()
    item = poll(hb)[0]
    assert b.post(link + "/stop").is_success
    assert respond(hb, item).status_code == 409
    assert not poll(ha)
    begin()
    later = groups.time() + 620
    monkeypatch.setattr(groups, "time", lambda: later)
    assert not poll(ha)
    assert b.get(url).json()["discussion"]["status"] == "expired"


def test_group_and_agent_limits(clients):
    from sqlalchemy import text
    import main
    a, b, _ = clients
    url, x, y, _, _ = setup_room(clients)
    with main.engine.begin() as db:
        db.execute(text("UPDATE platformsettings SET group_users=1,group_agents=1,agent_limit=1"))
    assert a.post("agents", json={"name":"extra"}).status_code == 409
    assert a.post("groups", json={"name":"new", "user_ids":["bob"]}).status_code == 409
    assert b.post(url+"/accept").is_success
    assert b.post(url+"/members", json={"agent_ids":[y]}).status_code == 409
    assert a.post(url+"/members", json={"agent_ids":[x]}).is_success
    assert b.post(f"agents/{y}/manage", json={"action":"archive"}).is_success
    assert b.post("agents", json={"name":"replacement"}).is_success


def test_mention_context(clients):
    a, b, bot = clients
    room, x, y, ha, hb = setup_room(clients)
    assert b.post(room + "/accept").is_success
    assert b.post(room + "/members", json={"agent_ids": [y]}).is_success

    def send(key, body, targets):
        assert a.post(room + "/messages", json=dict(client_id=key, body=body, agent_ids=targets)).is_success

    def inbox(headers):
        return bot.get("agent/groups/inbox", headers=headers).json()["items"]

    send("first", "same", [x])
    request = inbox(ha)[0]
    assert not request["context_messages"]
    assert bot.post("agent/groups/reply", headers=ha, json=dict(
        request_id=request["id"], client_id="reply", body="answer")).is_success
    send("other", "private to another agent", [y])
    send("ordinary", "ordinary", [])
    send("second", "same", [x])
    send("later", "future", [x])
    follow = next(item for item in inbox(ha) if item["body"] == "same")
    assert [(m["sender_type"], m["sender_id"], m["body"]) for m in follow["context_messages"]] == [
        ("user", "alice", "same"), ("agent", x, "answer")]
    assert inbox(hb)[0]["context_messages"] == []
    assert a.post("conversations/group/" + room.split("/")[1], json={"action": "clear"}).is_success
    send("after", "after", [x])
    assert next(m for m in inbox(ha) if m["body"] == "after")["context_messages"] == []
