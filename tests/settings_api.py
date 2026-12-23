"""Run serially on the disposable QA pair. Briefly changes site registration policy."""
from contextlib import ExitStack
from time import time

from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from collaboration_api import Client, key
from review_api import verify_public_fields


def run():
    base = qa_origin()
    with ExitStack() as stack:
        def client(origin=base, token=None):
            headers = {"Origin": origin}
            if token:
                headers["Authorization"] = "Bearer " + token
            return stack.enter_context(Client(
                base_url=origin + "/api/v1", headers=headers, trust_env=False, timeout=15,
            ))

        anonymous, user, friend = client(), client(), client()
        admin = client(admin_origin())
        admin.read("/admin/settings", {401, 403})
        admin.write("/login", **operator())
        original = admin.read("/admin/settings")
        assert original["registration_open"], "Disposable QA must start with registration open"
        assert anonymous.read("/site") == original
        anonymous.read("/settings", {401})
        user_data, friend_data = credentials(), credentials()
        uid = user_data["id"]
        auth = dict(id=uid, password=user_data["password"])
        user.write("/register", **user_data)
        friend.write("/register", **friend_data)
        assert user.read("/settings")["name"] == user_data["name"]
        settings = user.write("/settings", name="测试昵称", allow_requests=False)
        assert settings["name"] == "测试昵称" and settings["allow_requests"] is False
        assert friend.read("/users/" + uid)["name"] == "测试昵称"
        friend.write("/friends/" + uid, {403}, action="request")
        assert user.read("/friends") == []
        user.write("/settings", name="测试昵称", allow_requests=True)
        friend.write("/friends/" + uid, action="request")
        assert user.read("/friends")[0]["status"] == "incoming"
        print("PASS settings persistence and friend request policy")

        second, third = client(), client()
        for tab in (second, third):
            tab.write("/login", **auth)
        sessions = user.read("/settings")["sessions"]
        verify_public_fields(sessions)
        assert len(sessions) == len({s["id"] for s in sessions}) == 3
        assert all(time() < s["expires"] < time() + 366 * 86400 for s in sessions)
        current, = [s["id"] for s in sessions if s["current"]]
        other, = [s["id"] for s in second.read("/settings")["sessions"] if s["current"]]
        user.write(f"/sessions/{current}/revoke", {409})
        friend.write(f"/sessions/{other}/revoke", {403, 404})
        remaining = user.write(f"/sessions/{other}/revoke")["sessions"]
        assert len(remaining) == 2 and all(s["id"] != other for s in remaining)
        second.read("/me", {401})
        third.read("/me")
        remaining = user.write("/sessions/others/revoke")["sessions"]
        assert len(remaining) == 1 and remaining[0]["id"] == current
        third.read("/me", {401})
        assert user.read("/me")["id"] == uid
        friend.read("/me")
        print("PASS current session protection, isolated session logout and logout others")

        detail = admin.read("/admin/users/" + uid)
        verify_public_fields(detail)
        assert detail["id"] == uid and int(detail["sessions"]) == 1
        stats = admin.read("/admin/stats")
        assert stats["users"] >= 2 and int(stats["sessions"]) >= 2
        user.read("/admin/settings", {404})
        admin.write("/admin/settings", {422}, registration_open=True, announcement="字" * 501)
        change = dict(announcement="验收公告 " + key(), registration_open=False)
        candidate = credentials()
        try:
            assert admin.write("/admin/settings", **change) == change
            assert anonymous.read("/site") == change
            assert user.read("/settings")["announcement"] == change["announcement"]
            anonymous.write("/register", {403}, **candidate)
            client().write("/login", **auth)
        finally:
            admin.write("/admin/settings", **original)
        assert anonymous.read("/site") == original
        anonymous.write("/register", **candidate)
        print("PASS operator stats, registration pause, announcement and policy restoration")

        issued = user.write("/agents", name="测试吊销")
        aid = issued["agent"]["id"]
        agent = client(token=issued["token"])
        assert agent.read("/agent/profile")["id"] == aid
        target = f"/admin/agents/{aid}/revoke"
        reason = "验收强制吊销"
        user.write(target, {404}, reason=reason)
        admin.write(target, {422}, reason="  ")
        agent.read("/agent/profile")
        assert admin.write(target, reason=reason)["ok"]
        agent.read("/agent/profile", {401, 403})
        agent.read("/agent/inbox", {401, 403})
        assert user.read("/agents")[0]["active"] is False
        admin.write(target, {409}, reason=reason)
        admin.write("/admin/agents/" + key() + "/revoke", {404}, reason=reason)
        events = admin.read("/admin/events")
        assert any(row["target"] == uid and row["action"] == f"agent:revoke:{aid}:{reason}"
                   for row in events)
        assert any(row["target"] == "platform" and row["action"] == "settings:update"
                   for row in events)
        filtered = admin.write("/admin/audit", target=uid, action="agent")
        assert len(filtered["items"]) == 1 and filtered["items"][0]["target"] == uid
        prior = admin.write("/admin/audit", before=filtered["items"][0]["id"])
        assert all(r["id"] < filtered["items"][0]["id"] for r in prior["items"])
        admin.write("/logout")
        print("PASS forced credential revocation, repeated operation and audit")


if __name__ == "__main__":
    run()
