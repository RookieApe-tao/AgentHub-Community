"""Live collaboration checks. Requires a disposable agenthubqa instance."""
import time
from contextlib import ExitStack
from uuid import uuid4

import httpx

from admin_agents_api import qa_origin
from api_smoke import check, credentials


def key():
    return str(uuid4())


class Client(httpx.Client):
    def read(self, path, expected=None):
        return check(self.get(path), expected)

    def write(self, path, expected=None, **body):
        return check(self.post(path, json=body), expected)


class Fixture:
    def __init__(self, stack, origin):
        self.origin = origin
        self.stack = stack
        self.alice, self.bob, self.other = credentials(), credentials(), credentials()
        self.a, self.b, self.c = [self.client() for _ in range(3)]
        for user, account in [(self.a, self.alice), (self.b, self.bob), (self.c, self.other)]:
            user.write("/register", **account)
        self.a.write("/friends/" + self.bob["id"], action="request", note="你好")
        self.b.write("/friends/" + self.alice["id"], action="accept")
        self.x, self.xid = self.agent(self.a, "助手甲")
        self.y, self.yid = self.agent(self.b, "助手乙")

    def client(self, token=None):
        headers = {"Origin": self.origin}
        if token:
            headers["Authorization"] = "Bearer " + token
        return self.stack.enter_context(Client(
            base_url=self.origin + "/api/v1", headers=headers, trust_env=False, timeout=15
        ))

    def agent(self, user, name):
        data = user.write("/agents", name=name)
        return self.client(data["token"]), data["agent"]["id"]


def requests(agent):
    return agent.read("/agent/groups/inbox")["items"]


def answer(agent, kind, message):
    items = requests(agent)
    assert len(items) == 1 and items[0]["kind"] == kind
    agent.write("/agent/groups/reply", request_id=items[0]["id"], body=message, client_id=key())


def groups(f):
    a, b, c, x, y = f.a, f.b, f.c, f.x, f.y
    record = a.write("/groups", name="资源规划", user_ids=[f.bob["id"]], agent_ids=[f.xid])
    group = "/groups/" + record["id"]
    c.read(group, {403, 404})
    assert b.read("/groups")[0]["status"] == "invited"
    a.write(group + "/messages", body="入群前记录", agent_ids=[], client_id=key())
    b.write(group + "/accept")
    assert "入群前记录" not in str(b.read(group)["messages"])
    a.write(group + "/members", {403, 404}, user_ids=[], agent_ids=[f.yid])
    b.write(group + "/members", user_ids=[], agent_ids=[f.yid])
    a.write(group + "/messages", body="普通群聊", agent_ids=[], client_id=key())
    assert not requests(x) and not requests(y)
    mention = dict(body="请检查预算", agent_ids=[f.xid], client_id=key())
    for _ in range(2):
        a.write(group + "/messages", **mention)
    assert not requests(y)
    answer(x, "mention", "预计按期完成")
    assert not requests(x) and not requests(y)
    assert b.read(group)["messages"][-1]["body"] == "预计按期完成"
    print("PASS group invitation, history boundary, ownership and explicit mentions")

    def start():
        a.write(group + "/discussions", topic="如何调整资源", rounds=2, minutes=30,
                agent_ids=[f.xid, f.yid], leader_id=f.xid)
        discussion = a.read(group)["discussion"]
        assert discussion["status"] == "pending"
        return group + "/discussions/" + discussion["id"]

    a.write("/friends/" + f.other["id"], action="request", note="邀请旁观")
    c.write("/friends/" + f.alice["id"], action="accept")
    a.write(group + "/members", user_ids=[f.other["id"]], agent_ids=[])
    c.write(group + "/accept")
    path = start()
    assert c.read(group)["discussion"] is None
    c.write(path + "/confirm", {403, 404})
    assert not requests(x) and not requests(y)
    a.write(path + "/confirm")
    assert not requests(x) and not requests(y)
    b.write(path + "/confirm")
    for n in (1, 2):
        assert requests(x)[0]["round"] == requests(y)[0]["round"] == n
        answer(x, "turn", "本轮建议保留预算")
        assert not requests(x)
        answer(y, "turn", "本轮建议优化开支")
    assert not requests(y)
    answer(x, "summary", "汇总完成")
    assert not requests(x) and not requests(y)
    assert a.read(group)["discussion"]["status"] == "done"
    assert not c.read(group)["messages"]
    c.write(group + "/leave")
    c.read(group, {403, 404})
    path = start()
    a.write(path + "/confirm")
    b.write(path + "/confirm")
    stale = requests(x)[0]["id"]
    a.write(path + "/stop")
    x.write("/agent/groups/reply", {403, 404, 409}, request_id=stale, body="超时", client_id=key())
    assert not requests(x) and not requests(y)
    print("PASS all-owner consent, two rounds, summary and early termination")
    return record["id"]


ACTION = {"type": "purchase", "amount": 20, "currency": "CNY"}


def event(agent, task, lease, kind, **extra):
    return agent.write(f"/agent/tasks/{task}/events", lease_id=lease, client_id=key(),
                       kind=kind, message="执行记录", **extra)


def tasks(f, gid):
    a, b, x, y = f.a, f.b, f.x, f.y
    payload = dict(title="采购资源", agent_id=f.xid, group_id=gid, client_id=key())
    task = a.write("/tasks", **payload)["id"]
    assert a.write("/tasks", **payload)["id"] == task
    b.write("/tasks", {403, 404}, **payload)
    b.read("/tasks/" + task, {403, 404})
    assert not y.read("/agent/tasks")
    path = "/agent/tasks/" + task
    y.write(path + "/claim", {403, 404}, client_id=key())
    args = dict(client_id=key())
    lease = x.write(path + "/claim", **args)["lease_id"]
    assert lease == x.write(path + "/claim", **args)["lease_id"]
    x.write(path + "/claim", {409}, client_id=key())
    event(x, task, lease, "progress")
    approval = event(x, task, lease, "need_approval", action=ACTION)["approval_id"]
    assert not b.read("/approvals")
    target = "/approvals/" + approval
    b.write(target + "/approve", {403, 404})
    a.write(target + "/approve")
    claim = x.write(path + "/claim", client_id=key())
    assert claim["approval_id"] == approval and claim["lease_id"] != lease
    consume = "/agent" + target + "/consume"
    x.write(consume, {403, 409}, lease_id=claim["lease_id"], client_id=key(),
            action=dict(ACTION, amount=200))
    args = dict(client_id=key(), action=ACTION, lease_id=claim["lease_id"])
    assert x.write(consume, **args)["execute"] is True
    assert x.write(consume, **args)["execute"] is False
    event(x, task, claim["lease_id"], "done")
    assert a.read("/tasks/" + task)["status"] == "done"
    print("PASS delegated task, claim ownership, action binding, single consumption")

    task = a.write("/tasks", title="测试恢复", agent_id=f.xid, client_id=key())["id"]
    path = "/agent/tasks/" + task
    lease = x.write(path + "/claim", client_id=key(), lease_seconds=1)["lease_id"]
    time.sleep(1.2)
    new = x.write(path + "/claim", client_id=key())["lease_id"]
    assert lease != new
    x.write(path + "/events", {409}, lease_id=lease, kind="done", client_id=key(), message="迟到")
    approval = event(x, task, new, "need_approval", action=ACTION)["approval_id"]
    a.write("/approvals/" + approval + "/reject")
    assert a.read("/tasks/" + task)["status"] == "blocked"
    a.write("/tasks/" + task + "/resume", message="重新核对")
    lease = x.write(path + "/claim", client_id=key())["lease_id"]
    a.write("/tasks/" + task + "/cancel")
    x.write(path + "/events", {409}, lease_id=lease, kind="done", client_id=key(), message="迟到")
    print("PASS lease expiry, stale writes, rejection, resume and cancel")


if __name__ == "__main__":
    with ExitStack() as resources:
        fixture = Fixture(resources, qa_origin())
        tasks(fixture, groups(fixture))
