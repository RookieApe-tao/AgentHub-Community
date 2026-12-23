"""Appeal lifecycle against the two isolated QA services."""
from contextlib import ExitStack

from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from collaboration_api import Client
from review_api import verify_public_fields


def run():
    with ExitStack() as stack:
        def client(origin):
            return stack.enter_context(Client(
                base_url=origin + "/api/v1", headers={"Origin": origin},
                timeout=15, trust_env=False,
            ))

        origin = qa_origin()
        user, outsider, admin = client(origin), client(origin), client(admin_origin())
        person, other = credentials(), credentials()
        user.write("/register", **person)
        outsider.write("/register", **other)
        auth = {"id": person["id"], "password": person["password"]}
        note = "我的账号突然被封停，申请重新核对处理记录。"
        target = "/admin/users/" + person["id"]
        user.write("/appeals", {403}, **auth, body=note)
        admin.read("/admin/appeals", {401, 403})
        admin.write("/login", **operator())
        admin.write(target, disabled=True, reason="临时测试封号")
        user.write("/login", {403}, **auth)
        user.write("/appeals/status", {401}, id=person["id"], password=other["password"])
        user.write("/appeals", {401}, id=person["id"], password=other["password"], body=note)
        user.read("/me", {401})
        for text in ["太短", "字" * 2001]:
            user.write("/appeals", {422}, **auth, body=text)
        assert user.write("/appeals/status", **auth) == {"disabled": True, "appeals": []}
        print("PASS blocked login, account verification, required appeal length")

        def submit():
            response = user.write("/appeals", **auth, body=note)
            verify_public_fields(response)
            item = response["appeals"][0]
            assert response["disabled"] and item["status"] == "pending"
            assert item["body"] == note and "actor" not in item
            user.read("/me", {401})
            rows = admin.read("/admin/appeals")
            verify_public_fields(rows)
            assert any(row["id"] == item["id"] for row in rows)
            return "/admin/appeals/" + item["id"]

        path = submit()
        user.write("/appeals", {409}, **auth, body=note)
        outsider_status = outsider.write("/appeals/status", id=other["id"], password=other["password"])
        assert not outsider_status["appeals"]
        outsider.write(path, {404}, approve=True, reply="无权限")
        admin.write(path, {422}, approve=False, reply=" ")
        admin.write(path, approve=False, reply="请补充情况")
        history = user.write("/appeals/status", **auth)
        assert history["disabled"] and history["appeals"][0]["status"] == "rejected"
        assert history["appeals"][0]["reply"] == "请补充情况"
        admin.write(path, {409}, approve=True, reply="重复复核")
        user.write("/login", {403}, **auth)
        print("PASS pending uniqueness, privacy, rejection, reply, decision finality")

        admin.write(submit(), approve=True, reply="核实后解封")
        history = user.write("/appeals/status", **auth)
        assert not history["disabled"] and history["appeals"][0]["status"] == "approved"
        assert history["appeals"][0]["reply"] == "核实后解封"
        user.read("/me", {401})
        user.write("/login", **auth)
        events = admin.read("/admin/events")
        actions = {e["action"] for e in events if e["target"] == person["id"]}
        assert {"appeal:approved", "appeal:rejected"} <= actions
        admin.write(target, disabled=True, reason="验证手动解封")
        submit()
        admin.write(target, disabled=False)
        history = user.write("/appeals/status", **auth)
        assert not history["disabled"] and history["appeals"][0]["status"] == "approved"
        admin.write("/logout")
        print("PASS approval, re-login, audit and manual recovery")


if __name__ == "__main__":
    run()
