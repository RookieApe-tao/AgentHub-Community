"""Validate scoped and audited message review on disposable QA accounts only."""
import json
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta

from admin_agents_api import admin_origin, operator, qa_origin
from collaboration_api import Client, Fixture, key


def verify_public_fields(data):
    """No credentials, including in nested content or metadata."""
    if isinstance(data, dict):
        for field, value in data.items():
            if any(w in field.lower() for w in ("password", "token", "cookie", "secret", "hash")):
                raise AssertionError("Review payload exposed a credential field")
            verify_public_fields(value)
    if isinstance(data, list):
        for item in data:
            verify_public_fields(item)


def run():
    with ExitStack() as stack:
        f = Fixture(stack, qa_origin())
        base = admin_origin()
        admin = stack.enter_context(Client(
            base_url=base + "/api/v1", headers={"Origin": base}, trust_env=False, timeout=12
        ))
        marker = key()
        outgoing = "验收消息" + marker
        incoming = "验收回复" + marker
        unrelated = "无关消息" + marker
        f.a.write("/messages/" + f.bob["id"], client_id=key(), body=outgoing)
        f.b.write("/messages/" + f.alice["id"], client_id=key(), body=incoming)
        f.b.write("/friends/" + f.other["id"], action="request", note="测试")
        f.c.write("/friends/" + f.bob["id"], action="accept")
        f.b.write("/messages/" + f.other["id"], client_id=key(), body=unrelated)
        f.a.write("/agents/" + f.xid + "/messages", body="助手消息" + marker, client_id=key())
        f.x.write("/agent/messages", body="助手答复" + marker, client_id=key())
        day = (datetime.now(UTC) + timedelta(hours=8)).date()
        reason = "测试审核" + marker[:8]
        query = dict(id=f.alice["id"], start=str(day), end=str(day), kind="all",
                     reason=reason, page=1, limit=50)
        path = "/admin/review"
        admin.write(path, {401, 403}, **query)
        f.a.write(path, {404}, **query)
        admin.write("/login", **operator())
        missing = dict(query)
        missing.pop("reason")
        admin.write(path, {400, 422}, **missing)
        admin.write(path, {400, 422}, **dict(query, reason="  "))
        admin.write(path, {400, 422}, **dict(query, id=""))
        admin.write(path, {400, 422}, **dict(query, start=str(day + timedelta(days=1))))
        print("PASS operator authorization, required reason and date range")

        def review(**updates):
            result = admin.write(path, **dict(query, **updates))
            verify_public_fields(result)
            for item in result["items"]:
                assert set(item) == {"id", "kind", "sender", "recipient", "body", "created_at"}
            return result

        data = review()
        assert {i["body"] for i in data["items"]} == {
            outgoing, incoming, "助手消息" + marker, "助手答复" + marker
        }
        assert unrelated not in json.dumps(data, ensure_ascii=False)
        assert {r["body"] for r in review(kind="friend")["items"]} == {incoming, outgoing}
        assert {r["body"] for r in review(kind="agent")["items"]} == {
            "助手消息" + marker, "助手答复" + marker
        }
        first = review(limit=2)
        second = review(page=2, limit=2)
        assert first["has_more"] and not second["has_more"]
        assert first["items"] + second["items"] == data["items"]
        previous = str(day - timedelta(days=1))
        assert not review(start=previous, end=previous)["items"]
        print("PASS exact account, date, category, pagination and credential exclusion")

        events = [item for item in admin.read("/admin/events")
                  if item["target"] == f.alice["id"] and item["action"].startswith("review:")]
        verify_public_fields(events)
        assert len(events) == 6
        assert all(row["actor"] == "qaadmin" and reason in row["action"] for row in events)
        assert any(str(day) in row["action"] and "friend" in row["action"] for row in events)
        assert marker not in json.dumps(events, ensure_ascii=False)
        admin.write("/logout")
        print("PASS audit actor, subject, reason, scope and body exclusion")


if __name__ == "__main__":
    run()
