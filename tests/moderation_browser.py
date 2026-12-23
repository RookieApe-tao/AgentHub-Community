"""Serial QA only. Test messages, operator decisions and literal rules."""
from contextlib import ExitStack
from playwright.sync_api import expect, sync_playwright

from admin_agents_api import admin_origin, operator, qa_origin
from browser_smoke import assert_width, button
from collaboration_api import Client, Fixture, key, answer


def run():
    with ExitStack() as stack:
        site, console = qa_origin(), admin_origin()
        admin = stack.enter_context(Client(base_url=console+"/api/v1", headers={"Origin":console}, trust_env=False))
        admin.read("/admin/reports", {401,403})
        admin.write("/login", **operator())
        f = Fixture(stack, site)
        endpoint = "/messages/" + f.bob["id"]
        marker = key()
        msg = f.a.write(endpoint, body=marker, client_id=key())
        report = "/conversations/friend/" + f.alice["id"] + "/report"
        f.c.write(report, {403}, message_id=msg["id"], reason="test")
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            def page(origin, client, suffix=""):
                tab = browser.new_page(viewport={"width":390, "height":844})
                tab.context.add_cookies([dict(name=k,value=v,url=origin) for k,v in client.cookies.items()])
                tab.goto(origin+suffix, wait_until="domcontentloaded", timeout=60000)
                return tab

            home = page(site, f.b)
            home.get_by_role("button", name=f.alice["name"]).first.click()
            button(home, "举报消息")
            home.get_by_label("举报原因").fill("QA 测试")
            with home.expect_response("**/report") as event:
                button(home,"提交举报")
            assert event.value.ok, event.value.status
            rid = event.value.json()["id"]
            f.b.write(report, {409}, message_id=msg["id"], reason="again")
            assert marker not in str(admin.read("/admin/reports"))
            panel = page(console, admin, "/#reports")
            button(panel, "查看证据")
            panel.fill("#ban","测试复核")
            panel.click("#confirm")
            expect(panel.locator(".reportEvidence").first).to_contain_text(marker)
            assert_width(panel)
            button(panel,"确认违规并警告")
            panel.fill("#ban","已核实违规内容")
            panel.click("#confirm")
            expect(panel.locator("#actionDialog")).not_to_be_visible()
            admin.write(f"/admin/reports/{rid}/decision", {409}, decision="dismiss",reason="replay")
            assert any("已核实违规内容" in n["body"] for n in f.b.read("/notifications"))
            assert any(n["title"]=="消息违规警告" for n in f.a.read("/notifications"))
            events = admin.read("/admin/paged/audit?action=moderation")["items"]
            assert any(e["action"] == f"moderation:warn:{rid}" for e in events)
            assert marker not in str(events)
            print("PASS mobile report, scoped evidence, warning, notifications, replay and audit", flush=True)
            panel.locator("[data-page=rules]").evaluate("e=>e.click()")
            term = "qa"+key()
            panel.fill("#rulePhrase",term)
            button(panel,"添加并启用")
            with panel.expect_response("**/admin/rules") as result:
                panel.click("#confirm")
            rule = result.value.json()["id"]
            try:
                f.a.write(endpoint, {422}, body=term.upper(),client_id=key())
                f.x.write("/agent/messages", {422}, body=term,client_id=key())
                admin.write("/admin/rules", {409}, phrase=term.upper())
                assert_width(panel)
                panel.locator(".moderationItem").filter(has_text=term).get_by_text("停用",exact=True).click()
                panel.click("#confirm")
                expect(panel.locator(".moderationItem").filter(has_text=term)).to_contain_text("已停用")
                f.a.write(endpoint, body=term,client_id=key())
            finally:
                admin.write(f"/admin/rules/{rule}", {200,409}, enabled=False)
            print("PASS rule creation, duplicate prevention, user and agent enforcement and restoration")
            browser.close()

        room = f.a.write("/groups", name="管理验收", user_ids=[f.bob["id"]], agent_ids=[f.xid])["id"]
        path = "/groups/" + room
        report = "/conversations/group/" + room + "/report"
        old = f.a.write(path+"/messages", body="before", agent_ids=[], client_id=key())
        f.b.write(path+"/accept")
        f.b.write(report, {404}, message_id=old["id"], reason="unseen")
        f.a.write(path+"/messages", body="mention", agent_ids=[f.xid], client_id=key())
        answer(f.x, "mention", "agent reply")
        mid = f.b.read(path)["messages"][-1]["id"]
        rid = f.b.write(report, message_id=mid, reason="QA")["id"]
        f.b.write(path+"/leave")
        assert admin.write(f"/admin/reports/{rid}/evidence", reason="QA")["body"] == "agent reply"
        admin.write(f"/admin/reports/{rid}/decision", decision="warn", reason="QA")
        assert any("你名下的助手" in n["body"] for n in f.a.read("/notifications"))
        assert not any("你名下的助手" in n["body"] for n in f.b.read("/notifications"))
        direct = f.x.write("/agent/messages", body="QA", client_id=key())
        rid = f.a.write("/conversations/agent/"+f.xid+"/report", message_id=direct["id"], reason="QA")["id"]
        admin.write(f"/admin/reports/{rid}/decision", decision="dismiss", reason="QA")
        assert "未认定违规" in f.a.read("/notifications")[0]["body"]
        print("PASS group visibility, preserved evidence, assistant owner warning and dismissal")


if __name__ == "__main__":
    run()
