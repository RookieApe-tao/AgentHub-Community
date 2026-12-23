"""Black-box checks for a disposable AgentHub instance. Creates three accounts."""
import argparse
import secrets
from contextlib import ExitStack
from uuid import uuid4

import httpx


def test_origin():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18780)
    parser.add_argument("--test-db", action="store_true", required=True,
                        help="Confirm this local service uses a disposable test DB")
    return f"http://127.0.0.1:{parser.parse_args().port}"


def credentials():
    uid = "qa" + secrets.token_hex(5)
    password = "Qa!" + secrets.token_hex(12)
    return dict(id=uid, name="用户" + uid[-6:], password=password, confirm_password=password)


def check(response, expected=None):
    ok = response.is_success if expected is None else response.status_code in expected
    if not ok:
        request = response.request
        raise AssertionError(f"{request.method} {request.url.path} returned "
                             f"{response.status_code}, expected {expected or '2xx'}")
    if response.content and response.is_success:
        return response.json()


def run():
    base = test_origin()
    with ExitStack() as stack:
        def client():
            return stack.enter_context(httpx.Client(
                base_url=base + "/api/v1", headers={"Origin": base},
                trust_env=False, timeout=12,
            ))

        a, b, c = (client() for _ in range(3))
        alice, bob, carol = (credentials() for _ in range(3))
        aid, bid = alice["id"], bob["id"]
        check(a.get("/me"), {401, 403})
        check(a.get("/friends"), {401, 403})
        missing = dict(alice)
        missing.pop("confirm_password")
        check(a.post("/register", json=missing), {422})
        check(a.post("/register", json=dict(alice, confirm_password="not-the-same")), {422})
        for reserved in ("momo", "sysadmin", "qaadmin"):
            check(a.post("/register", json=dict(alice, id=reserved)), {409})
        print("PASS required password confirmation and reserved operator names")
        for user, data in [(a, alice), (b, bob), (c, carol)]:
            result = check(user.post("/register", json=data))
            assert result == {"id": data["id"], "name": data["name"]}
            assert check(user.get("/me")) == result
            assert check(user.get("/friends")) == []
        assert check(a.get(f"/users/{bid}")) == {"id": bid, "name": bob["name"]}
        check(a.get(f"/users/{bid[:-1]}"), {404})
        print("PASS registration, isolated sessions and exact lookup")

        def relation(user, peer, action, expected=None):
            return check(user.post(f"/friends/{peer}", json={
                "action": action, "note": "你好" if action == "request" else "",
            }), expected)

        blocked = {400, 403, 404, 409, 422}
        relation(a, aid, "request", blocked)
        relation(a, bid, "request")
        relation(a, bid, "request", {409})
        relation(a, bid, "accept", blocked)
        relation(b, aid, "withdraw", {403})
        relation(c, aid, "accept", blocked)
        outgoing = check(a.get("/friends"))
        incoming = check(b.get("/friends"))
        assert len(outgoing) == len(incoming) == 1
        assert outgoing[0]["status"] == "outgoing" and outgoing[0]["user"]["id"] == bid
        assert incoming[0]["status"] == "incoming" and incoming[0]["user"]["id"] == aid
        assert incoming[0]["note"] == "你好"
        assert not check(c.get("/friends"))
        check(a.get(f"/messages/{bid}"), {403, 404})
        relation(a, bid, "withdraw")
        assert not check(b.get("/friends"))
        relation(a, bid, "request")
        relation(b, aid, "reject")
        assert not check(a.get("/friends"))
        relation(a, bid, "request")
        relation(b, aid, "accept")
        for user in (a, b):
            assert [r["status"] for r in check(user.get("/friends"))] == ["friend"]
        print("PASS request, withdrawal, rejection, approval and access control")

        outbound = dict(body="你好！", client_id=str(uuid4()))
        reply = dict(body="已收到", client_id=str(uuid4()))
        check(a.post(f"/messages/{bid}", json=outbound))
        check(a.post(f"/messages/{bid}", json=outbound))
        check(b.post(f"/messages/{aid}", json=reply))
        check(c.post(f"/messages/{aid}", json=reply), {403, 404})
        check(c.get(f"/messages/{bid}"), {403, 404})
        history = check(a.get(f"/messages/{bid}"))
        assert [(r["sender"], r["body"]) for r in history] == [
            (aid, outbound["body"]), (bid, reply["body"])]
        assert check(b.get(f"/messages/{aid}")) == history
        check(a.post(f"/messages/{bid}", json={**outbound, "body": "变更内容"}), {409})
        cid = carol["id"]
        relation(c, aid, "request")
        relation(a, cid, "accept")
        assert check(c.get(f"/messages/{aid}")) == []
        check(a.post(f"/messages/{cid}", json=outbound), {409})
        check(c.post(f"/messages/{aid}", json=dict(body="单独会话", client_id=str(uuid4()))))
        assert check(a.get(f"/messages/{bid}")) == history
        print("PASS two-way messaging, deduplication and conversation isolation")

        check(a.post("/logout"))
        check(a.get("/me"), {401, 403})
        check(a.get(f"/messages/{bid}"), {401, 403})
        logged_in = check(a.post("/login", json={"id": aid, "password": alice["password"]}))
        assert logged_in == {"id": aid, "name": alice["name"]}
        assert check(a.get(f"/messages/{bid}")) == history
        print("PASS logout, login and history retention")


if __name__ == "__main__":
    run()
