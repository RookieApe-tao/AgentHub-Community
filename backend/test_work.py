"""Reproducible lease and approval boundary tests with a controlled clock."""
import work
from test_api import clients, register  # noqa: F401


def setup(clients):
    user, bot, other = clients
    register(user, "alice")
    register(other, "bob")
    secret = user.post("agents", json={"name": "Muse"}).json()
    bot.headers["Authorization"] = "Bearer " + secret["token"]
    data = dict(agent_id=secret["agent"]["id"], title="核对账单", client_id="task")
    task = user.post("tasks", json=data).json()
    assert user.post("tasks", json=data).json()["id"] == task["id"]
    assert user.post("tasks", json={**data, "title": "changed"}).status_code == 409
    return user, bot, other, "tasks/" + task["id"]


def post(c, path, **data):
    r = c.post(path, json=data)
    assert r.is_success, r.text
    return r.json()


def test_timeout_recovery(clients, monkeypatch):
    clock = 1700000000
    monkeypatch.setattr(work, "now", lambda: clock)
    user, bot, other, task = setup(clients)
    path = "agent/" + task
    assert other.get(task).status_code == 404
    lease = post(bot, path + "/claim", client_id="first", lease_seconds=20)["lease_id"]
    clock += 16
    renewed = post(bot, path + "/renew", client_id="renew", lease_id=lease, lease_seconds=30)
    clock += 8
    assert post(bot, path + "/renew", client_id="renew", lease_id=lease, lease_seconds=30) == renewed
    assert user.get(task).json()["status"] == "claimed"
    clock += 30
    assert user.get(task).json()["status"] == "pending"
    assert bot.post(path + "/claim", json={"client_id": "first"}).status_code == 409
    lease = post(bot, path + "/claim", client_id="second")["lease_id"]
    args = dict(lease_id=lease, client_id="ask", kind="need_approval", message="确认收件人",
                action={"to": "demo@example.com"}, ttl_seconds=10)
    request = post(bot, path + "/events", **args)
    assert post(bot, path + "/events", **args) == request
    clock += 11
    a = "approvals/" + request["approval_id"]
    assert user.post(a + "/approve").status_code == 409
    assert user.get(task).json()["status"] == "blocked"
    assert user.get("approvals").json()[0]["status"] == "expired"


def test_uncertain_side_effect(clients, monkeypatch):
    clock = 1700000000
    monkeypatch.setattr(work, "now", lambda: clock)
    user, bot, other, task = setup(clients)
    path = "agent/" + task
    lease = post(bot, path + "/claim", client_id="first")["lease_id"]
    action = {"amount": 10, "currency": "CNY"}
    data = post(bot, path + "/events", lease_id=lease, client_id="ask", kind="need_approval",
                message="确认支付", action=action)
    a = "approvals/" + data["approval_id"]
    assert other.post(a + "/approve").status_code == 404
    post(user, a + "/approve")
    lease = post(bot, path + "/claim", client_id="next", lease_seconds=10)["lease_id"]
    params = dict(lease_id=lease, action=action, client_id="use")
    endpoint = "agent/" + a + "/consume"
    assert post(bot, endpoint, **params)["execute"]
    assert not post(bot, endpoint, **params)["execute"]
    assert bot.post(endpoint, json={**params, "client_id": "again"}).status_code == 409
    clock += 11
    assert bot.get("agent/tasks").json() == []
    assert user.get(task).json()["status"] == "blocked"
    assert user.post(task + "/resume").status_code == 422
    post(user, task + "/resume", message="已核实，无需重复付款")
    lease = post(bot, path + "/claim", client_id="check")["lease_id"]
    event = dict(lease_id=lease, kind="done", message="已完成", client_id="result",
                 result={"summary": "已核实"})
    assert post(bot, path + "/events", **event) == post(bot, path + "/events", **event)
    assert user.get(task).json()["history"][-1]["result"] == event["result"]
