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
        assert first["reply_by"] > 0
        assert first["round"] == i and len(first["context"]) == (i-1)*2
        assert respond(ha, first).is_success
        assert not poll(ha)
        assert respond(hb, poll(hb)[0]).is_success
    summary = poll(ha)[0]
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
