"""Run only with the disposable Compose pair and QA_ADMIN_PASSWORD."""
from base64 import b64encode
from contextlib import ExitStack

from playwright.sync_api import expect, sync_playwright

from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from browser_smoke import assert_width, button
from collaboration_api import Client, key


def run():
    with ExitStack() as stack:
        site, console = qa_origin(), admin_origin()

        def client(origin, **headers):
            return stack.enter_context(Client(base_url=origin + "/api/v1",
                headers={"Origin": origin, **headers}, trust_env=False, timeout=30))

        admin, user = client(console), client(site)
        admin.write("/login", **operator())
        uid = user.write("/register", **credentials())["id"]
        issue = user.write("/agents", name="共享额度")
        agent = client(site, Authorization="Bearer " + issue["token"])
        files = "/conversations/agent/" + issue["agent"]["id"] + "/files"
        quota = "/admin/storage/" + uid + "/quota"
        admin.write(quota, {422}, quota_mib=-2, previous=None, reason="test")
        admin.write(quota, quota_mib=1, previous=None, reason="设置上限")
        admin.write(quota, {409}, quota_mib=0, previous=None, reason="过期表单")
        payload = dict(name="qa.txt", client_id=key(), content=b64encode(b"a"*524288).decode())
        first = user.write(files, **payload)
        agent.write("/agent/files", **payload)
        assert user.write(files, **payload) == first
        small = dict(name="qa.txt", client_id=key(), content="YQ==")
        agent.write("/agent/files", {413}, **small)
        user.write(files, {413}, **small)
        row = admin.read("/admin/storage?q=" + uid)["items"][0]
        assert row["quota_mib"] == 1 and row["file_bytes"] == 1048576
        admin.write(quota, quota_mib=None, previous=1, reason="恢复")
        agent.write("/agent/files", **small)
        print("PASS exact shared quota, retry, stale update, rejection and reset", flush=True)

        for title in ("较早通知", "最新通知"):
            admin.write("/admin/notifications", title=title, body="公告验收正文", recipient=uid)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width":390,"height":844})
            page.context.add_cookies([dict(name=k, value=v, url=site) for k,v in user.cookies.items()])
            page.goto(site)
            dialog = page.get_by_role("dialog", name="公告与通知")
            expect(dialog).to_be_visible()
            expect(dialog.locator("summary").first).to_contain_text("最新通知")
            dialog.get_by_text("较早通知").click()
            expect(dialog.locator("details[open] p").last).to_have_text("公告验收正文")
            assert_width(page)
            button(page,"我知道了")
            with page.expect_response("**/api/v1/notifications"):
                page.reload()
            expect(page.get_by_role("button", name="公告与通知")).to_be_visible()
            expect(dialog).not_to_be_visible()
            button(page,"公告与通知")
            expect(dialog).to_be_visible()
            page.keyboard.press("Escape")
            admin.write("/admin/notifications", title="更新通知", body="新内容", recipient=uid)
            page.reload()
            expect(dialog).to_contain_text("更新通知")
            page.keyboard.press("Escape")
            settings = admin.read("/admin/settings")
            try:
                admin.write("/admin/settings", **{**settings, "announcement": "置顶公告验收"})
                page.set_viewport_size({"width":1360, "height":830})
                page.reload()
                expect(dialog.locator("section")).to_contain_text("置顶公告验收")
                expect(dialog.locator("summary").first).to_contain_text("更新通知")
            finally:
                admin.write("/admin/settings", **settings)
            print("PASS mobile notice dialog, history, dismissal, reopen and new delivery", flush=True)

            panel = browser.new_page(viewport={"width":390,"height":844})
            panel.context.add_cookies([dict(name=k,value=v,url=console) for k,v in admin.cookies.items()])
            panel.goto(console)
            panel.locator("[data-page=storage]").first.evaluate("e=>e.click()")
            panel.fill("#storageQ", uid)
            panel.locator("#storageResults tr").filter(has_text=uid).get_by_text("调整配额").click()
            panel.select_option("#quotaMode","limit")
            panel.fill("#quotaValue","0")
            panel.fill("#ban","验收暂停上传")
            panel.click("#confirm")
            expect(panel.locator("#storageResults")).to_contain_text("已达上限")
            assert_width(panel)
            audit = admin.read("/admin/paged/audit?action=storage&target=" + uid)
            assert any("验收暂停上传" in row["action"] for row in audit["items"])
            print("PASS mobile quota form and audit")
            browser.close()


if __name__ == "__main__":
    run()
