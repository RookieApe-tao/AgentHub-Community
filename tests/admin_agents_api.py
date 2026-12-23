"""QA-only integration checks for the admin API and agent HTTP lifecycle."""
import os
import subprocess
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import httpx

from api_smoke import check, credentials, test_origin


def compose(*args):
    cmd = ["docker", "compose", "-p", "agenthubqa", *args]
    return subprocess.check_output(
        cmd, cwd=Path(__file__).resolve().parents[1], text=True
    ).strip()


def qa_origin():
    base = test_origin()
    if base != "http://" + compose("port", "web", "80"):
        raise RuntimeError("Requested address is not the disposable agenthubqa web service")
    return base


def admin_origin():
    cmd = ["docker", "compose", "--env-file", ".env.qa-admin", "-f", "compose.admin.yml",
           "-p", "agenthubqa-admin", "port", "console", "8000"]
    addr = subprocess.check_output(
        cmd, cwd=Path(__file__).resolve().parents[1], text=True
    ).strip()
    if addr != "127.0.0.1:18782":
        raise RuntimeError("Expected a local disposable agenthubqa-admin instance")
    return "http://" + addr


def operator():
    return {"id": "qaadmin", "password": os.environ["QA_ADMIN_PASSWORD"]}



def run():
    base = qa_origin()
    with ExitStack() as stack:
        admin_base = admin_origin()

        def client(token=None, origin=base):
            headers = {"Origin": origin}
            if token:
                headers["Authorization"] = "Bearer " + token
            return stack.enter_context(httpx.Client(
                base_url=origin + "/api/v1", headers=headers, trust_env=False, timeout=15,
            ))

        def register():
            http = client()
            data = credentials()
            check(http.post("/register", json=data))
            return http, data

        user, person = register()
        other, _ = register()
        login = {"id": person["id"], "password": person["password"]}
        admin = client(origin=admin_base)
        check(admin.get("/admin/users"), {401, 403})
        check(admin.post("/register", json=credentials()), {404, 405})
        check(admin.post("/login", json=login), {401, 403})
        check(client().post("/login", json=operator()), {401, 403})
        check(admin.post("/login", json=operator()))
        info = check(admin.get("/me"))
        assert info["id"] == "qaadmin" and info["is_admin"]
        for path in ("/admin/users", "/admin/events"):
            check(user.get(path), {404})
        check(user.get(base + "/admin"), {404})
        # Exchange both raw cookies and their values under the receiving site's name.
        for source, destination, origin in ((admin, user, base), (user, admin, admin_base)):
            name = next(iter(destination.cookies))
            swapped = client(origin=origin)
            swapped.cookies.update(source.cookies)
            check(swapped.get("/me"), {401, 403})
            swapped.cookies.set(name, next(iter(source.cookies.values())), path="/api/v1")
            check(swapped.get("/me"), {401, 403})
        print("PASS separate operator login, route and session boundaries")
        users = check(admin.get("/admin/users"))
        assert all(set(row) == {"id", "name", "disabled"} for row in users)
        assert not any(row["id"] == "qaadmin" for row in users)
        bot = check(other.post("/agents", json={"name": "临时验收助手"}))["agent"]["id"]
        task = check(other.post("/tasks", json={
            "agent_id": bot, "title": "私密任务", "body": "私密内容", "client_id": str(uuid4()),
        }))
        bots = check(admin.get("/admin/agents"))
        tasks = check(admin.get("/admin/tasks"))
        assert any(row["id"] == bot for row in bots)
        assert any(row["id"] == task["id"] for row in tasks)
        assert all(set(row) == {"id", "owner", "last_seen", "active"} for row in bots)
        assert all(set(row) == {
            "id", "owner", "agent_id", "status", "created_at", "attempts", "deadline", "expires_at", "priority"
        } for row in tasks)
        assert any(row["id"] == person["id"] and not row["disabled"] for row in users)
        target = "/admin/users/" + person["id"]
        check(user.post(target, json={"disabled": True}), {404})
        check(admin.post(target + "/logout"))
        check(user.get("/me"), {401})
        check(user.post("/login", json=login))
        check(admin.post(target, json={"disabled": True}), {400, 422})
        check(admin.post(target, json={"disabled": True, "reason": "   "}), {400, 422})
        check(admin.post(target, json={"disabled": True, "reason": "验收临时封号"}))
        check(user.get("/me"), {401, 403})
        check(user.post("/login", json=login), {403})
        check(admin.post(target, json={"disabled": False}))
        check(user.get("/me"), {401})
        audit = check(admin.get("/admin/events"))
        actions = [row["action"] for row in audit if row["target"] == person["id"]]
        assert "enable" in actions and "disable:验收临时封号" in actions and len(actions) >= 3
        check(admin.post("/logout"))
        check(admin.get("/admin/users"), {401, 403})
        previous = client()
        check(previous.post("/login", json=login))
        check(user.post("/login", json=login))
        new = credentials()["password"]
        check(user.post("/password", json={
            "old_password": login["password"], "new_password": new,
        }))
        check(previous.get("/me"), {401})
        assert check(user.get("/me"))["id"] == person["id"]
        check(client().post("/login", json=login), {401, 403})
        check(client().post("/login", json=dict(login, password=new)))
        print("PASS admin guard, disabling, recovery and password replacement")

        data = check(user.post("/agents", json={"name": "运维助手"}))
        agent = client(data["token"])
        aid = data["agent"]["id"]
        path = f"/agents/{aid}"
        profile = check(agent.get("/agent/profile"))
        assert profile["id"] == aid and profile["name"] == "运维助手" and profile["poll_seconds"] == 0
        check(user.get("/agent/profile"), {401, 403})
        records = check(user.get("/agents"))
        assert len(records) == 1 and records[0]["id"] == aid
        assert "token" not in records[0] and "token_hash" not in records[0]
        assert all(row["id"] != aid for row in check(other.get("/agents")))
        check(other.get(path + "/messages"), {403, 404})
        check(other.post(path + "/rotate"), {403, 404})
        check(agent.get("/me"), {401, 403})
        check(user.get("/agent/inbox"), {401, 403})
        other_agent = client(check(other.post("/agents", json={"name": "助手"}))["token"])
        msg = dict(body="查询服务器状态", client_id=str(uuid4()))
        for _ in range(2):
            check(user.post(path + "/messages", json=msg))
        inbox = check(agent.get("/agent/inbox?limit=20"))["items"]
        assert len(inbox) == 1 and inbox[0]["body"] == msg["body"]
        assert not check(other_agent.get("/agent/inbox"))["items"]
        assert check(agent.get("/agent/inbox"))["items"] == inbox
        ack = {"event_ids": [inbox[0]["id"]]}
        check(other_agent.post("/agent/inbox/ack", json=ack), {404})
        for _ in range(2):
            check(agent.post("/agent/inbox/ack", json=ack))
        assert not check(agent.get("/agent/inbox"))["items"]
        reply = dict(body="服务运行正常", client_id=str(uuid4()))
        for _ in range(2):
            check(agent.post("/agent/messages", json=reply))
        history = check(user.get(path + "/messages"))
        assert [(m["sender"], m["body"]) for m in history] == [
            ("user", msg["body"]), ("agent", reply["body"])]
        print("PASS agent isolation, redelivery, acknowledgement and reply deduplication")

        replacement = client(check(user.post(path + "/rotate"))["token"])
        check(agent.get("/agent/inbox"), {401, 403})
        check(agent.get("/agent/profile"), {401, 403})
        assert check(replacement.get("/agent/profile"))["id"] == aid
        check(replacement.get("/agent/inbox"))
        check(user.post(path + "/revoke"))
        check(replacement.get("/agent/inbox"), {401, 403})
        check(replacement.get("/agent/profile"), {401, 403})
        assert not check(user.get("/agents"))[0]["active"]
        print("PASS credential rotation and revocation")


if __name__ == "__main__":
    run()
