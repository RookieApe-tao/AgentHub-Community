"""Read production-shaped operational metrics only against the disposable Compose pair."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from time import sleep

from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from collaboration_api import Client, key
from review_api import verify_public_fields


def run():
    with ExitStack() as stack:
        def client(origin, token=None):
            headers = {"Origin": origin}
            if token:
                headers["Authorization"] = "Bearer " + token
            return stack.enter_context(Client(
                base_url=origin + "/api/v1", headers=headers, trust_env=False, timeout=15
            ))

        site, console = qa_origin(), admin_origin()
        user, admin = client(site), client(console)
        for name in ("operations", "groups", "requests"):
            admin.read("/admin/" + name, {401, 403})
            user.read("/admin/" + name, {404})
        admin.write("/login", **operator())
        account = credentials()
        uid = user.write("/register", **account)["id"]
        details = "/admin/users/" + uid + "/detail"
        assert admin.read(details)["login_stats"]["success_logins"] == 0
        user.write("/login", id=uid, password=account["password"])
        assert admin.read(details)["login_stats"]["success_logins"] == 1
        notice = admin.write("/admin/notifications", recipient=uid, title="QA", body=key())
        received = user.read("/notifications")
        assert any(n["id"] == notice["id"] and n["body"] == notice["body"] for n in received)
        assert all("created_by" not in n for n in received)
        print("PASS PostgreSQL registration, explicit login count and targeted notification")
        issue = user.write("/agents", name="运营验收助手")
        aid = issue["agent"]["id"]
        agent = client(site, issue["token"])
        marker = key()
        agent.read("/agent/profile?debug=" + marker)
        client(site).read("/agent/profile?debug=" + marker, {401})
        for _ in range(8):
            valid = admin.read("/admin/requests?agent_id=" + aid)
            unassigned = admin.read("/admin/requests?category=unassigned")
            if valid["items"] and unassigned["items"]:
                break
            sleep(0.5)
        assert valid["items"] and unassigned["items"]
        assert all(r["agent_id"] == aid for r in valid["items"])
        assert all(r["agent_id"] is None and r["status"] == 401 for r in unassigned["items"])
        assert any(r["route"] == "/api/v1/agent/profile" and r["status"] == 200 for r in valid["items"])
        for result in (valid, unassigned):
            assert marker not in str(result) and issue["token"] not in str(result)
            verify_public_fields(result)
            assert len(result["items"]) <= 20
        print("PASS authenticated and unassigned request metadata, no secrets or query values")

        op = admin.read("/admin/operations")
        verify_public_fields(op)
        assert op["sessions"][uid] >= 1
        assert any(a["id"] == aid and a["state"] in {"online", "manual"} for a in op["agents"])
        today = datetime.now(timezone(timedelta(hours=8))).date()
        assert [d["day"] for d in op["trend"]] == [
            (today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)
        ]
        assert op["storage"]["database_bytes"] > 0
        assert op["alerts"]["unknown_401"] >= 1
        assert op["trend"][-1]["errors"] >= 1
        assert op["trend"][-1]["calls"] >= 2
        print("PASS seven calendar days, measured traffic, errors, sessions and storage")

        room = user.write("/groups", name="群冻结验收", agent_ids=[aid], user_ids=[])
        gid = room["id"]
        message = f"/groups/{gid}/messages"
        user.write(message, body=marker, client_id=key())
        details = next(r for r in admin.read("/admin/groups") if r["id"] == gid)
        assert set(details) == {"id", "owner", "name", "frozen", "people", "invited", "assistants"}
        assert details["people"] == details["assistants"] == 1 and not details["frozen"]
        target = f"/admin/groups/{gid}/freeze"
        user.write(target, {404}, frozen=True, reason="测试")
        admin.write(target, {422}, frozen=True, reason="  ")
        try:
            assert admin.write(target, frozen=True, reason="验收冻结")["frozen"]
            admin.write(target, {409}, frozen=True, reason="重复冻结")
            user.write(message, {403, 409, 423}, body=marker, client_id=key())
        finally:
            if next(r for r in admin.read("/admin/groups") if r["id"] == gid)["frozen"]:
                assert not admin.write(target, frozen=False, reason="验收解冻")["frozen"]
        user.write(message, body=marker, client_id=key())
        events = admin.write("/admin/audit", target=gid, action="group")["items"]
        assert [r["action"] for r in events] == ["group:unfreeze:验收解冻", "group:freeze:验收冻结"]
        assert marker not in str(events)
        print("PASS metadata-only group list, audited freeze, blocked delivery and restoration")

        board = admin.read("/admin/dashboard?days=7")
        verify_public_fields(board)
        assert board["days"] == 7 and board["timezone"] == "Asia/Shanghai"
        assert board["partial_today"] is True and isinstance(board["notes"], dict) and board["notes"]
        assert [row["day"] for row in board["items"]] == [
            (today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)
        ]
        assert board["items"][-1]["day"] == str(today)
        assert sum(row["registrations"] for row in board["items"]) >= 1
        assert board["items"][-1]["messages"] >= 1
        assert sum(row["messages"] for row in board["items"]) >= 1
        for row in board["items"]:
            assert {"registrations", "active_users", "messages", "tasks", "done_tasks",
                    "failed_tasks", "logins", "login_failures", "terminal_tasks", "success_rate"} <= set(row)
            if row["terminal_tasks"]:
                assert abs(row["success_rate"] - row["done_tasks"] / row["terminal_tasks"]) < 1e-9
            else:
                assert row["success_rate"] is None
        print("PASS Beijing-day dashboard, real registration/message totals and explicit success-rate denominator")

        paged_users = admin.read("/admin/paged/users?q=" + uid + "&page=1&size=15")
        verify_public_fields(paged_users)
        assert paged_users["total"] == 1 and len(paged_users["items"]) == 1
        assert paged_users["items"][0]["id"] == uid and paged_users["items"][0]["created_at"]
        detail = admin.read("/admin/users/" + uid + "/detail")
        verify_public_fields(detail)
        assert detail["account"]["id"] == uid and detail["account"]["created_at"]
        assert detail["login_events"] and any(e["method"] == "register" for e in detail["login_events"])
        assert detail["usage"]["owner"] == uid
        print("PASS filtered server-side user paging, registration timestamp, and account detail evidence")

        page_groups = admin.read("/admin/paged/groups?q=" + gid + "&page=1&size=15")
        verify_public_fields(page_groups)
        assert page_groups["total"] == 1 and page_groups["items"][0]["id"] == gid
        assert page_groups["items"][0]["messages"] >= 2
        print("PASS filtered group paging with message summary")

        pause = "/admin/agents/" + aid + "/pause"
        resume = "/admin/agents/" + aid + "/resume"
        admin.write(pause, {422}, reason="   ")
        assert admin.write(pause, reason="运营验收暂停") == {"ok": True, "id": aid, "paused": True}
        try:
            admin.write(pause, {409}, reason="重复暂停")
            paused_row = next(r for r in admin.read("/admin/paged/agents?q=" + aid + "&size=15")["items"] if r["id"] == aid)
            assert paused_row["paused"] is True and paused_row["archived"] is False
        finally:
            assert admin.write(resume, reason="运营验收恢复") == {"ok": True, "id": aid, "paused": False}
        agent_audit = admin.write("/admin/audit", target=uid, action="agent")["items"]
        assert any(e["action"] == "agent:pause:" + aid + ":运营验收暂停" for e in agent_audit)
        assert any(e["action"] == "agent:resume:" + aid + ":运营验收恢复" for e in agent_audit)
        # The session credential is untouched by a reversible pause/resume cycle.
        agent.read("/agent/profile")
        print("PASS audited reversible agent pause/resume, credential untouched, paged agent state")


if __name__ == "__main__":
    run()
