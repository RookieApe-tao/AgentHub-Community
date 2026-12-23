"""Exercise defaults only on the disposable QA Compose pair."""
import os
from base64 import b64encode
from contextlib import ExitStack

from playwright.sync_api import expect, sync_playwright

from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from browser_smoke import assert_width
from collaboration_api import Client, key


def run():
    with ExitStack() as stack:
        site, console = qa_origin(), admin_origin()

        def client(origin):
            return stack.enter_context(Client(base_url=origin + "/api/v1",
                headers={"Origin": origin}, trust_env=False, timeout=20))

        admin, user = client(console), client(site)
        path = "/admin/defaults"
        admin.read(path, {401, 403})
        admin.read("/admin/monitor", {401, 403})
        admin.write("/login", **operator())
        original = admin.read(path)
        public = admin.read("/admin/settings")
        admin.write(path, {422}, **{**original, "upload_kib": 0})
        uid = user.write("/register", **credentials())["id"]
        quota = "/admin/storage/" + uid + "/quota"
        issued = user.write("/agents", name="验收助手")
        agent = issued["agent"]["id"]
        bot = client(site)
        bot.headers["Authorization"] = "Bearer " + issued["token"]
        files = "/conversations/agent/" + agent + "/files"
        upload = dict(name="text.txt", client_id=key(), content="YQ==")
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome")
                page = browser.new_page(viewport={"width":390, "height":844})
                page.context.add_cookies([dict(name=k,value=v,url=console) for k,v in admin.cookies.items()])
                page.goto(console + "/#settings", wait_until="domcontentloaded", timeout=60000)
                page.fill("#default_quota_mib", "0")
                page.fill("#upload_kib", "1537")
                page.fill("#agent_limit", "1")
                page.fill("#group_agents", "0")
                page.fill("#group_users", "2")
                page.fill("#cpu_warn", "72")
                page.click("#defaultsForm button[type=submit]")
                expect(page.locator("#defaultsStatus")).to_have_text("系统默认值已保存")
                page.reload()
                expect(page.locator("#default_quota_mib")).to_have_value("0")
                expect(page.locator("#upload_kib")).to_have_value("1537")
                expect(page.locator("#announcement")).to_have_value(public["announcement"])
                assert_width(page)
                page.locator("[data-page=monitor]").evaluate("e=>e.click()")
                expect(page.locator("#monitorPanel")).to_contain_text("数据库大小")
                if os.getenv("QA_MONITOR_SAMPLE"):
                    expect(page.locator("#monitorPanel")).to_contain_text("CPU已达到 72%")
                    expect(page.locator("#monitorPanel")).to_contain_text("尚未发现本地备份")
                assert_width(page)
                browser.close()
            assert admin.read("/admin/monitor")["policy"]["cpu_warn"] == 72
            assert admin.read("/admin/settings") == public
            admin.write(path, {409}, **original)
            user.write(files, {413}, **upload)
            row = admin.read("/admin/storage?q="+uid)["items"][0]
            assert row["effective_mib"] == 0 and row["quota_mib"] is None
            admin.write(quota, quota_mib=-1, previous=None, reason="单独不限额")
            user.write(files, **upload)
            assert user.read("/upload-limit")["upload_kib"] == 1537
            user.write("/agents", {409}, name="超过上限")
            user.write("/groups", {409}, name="验收群", agent_ids=[agent])
            data = b"a" * (1537 * 1024)
            for endpoint, sender in ((files, user), ("/agent/files", bot)):
                result = sender.write(endpoint, name="large.txt", client_id=key(), content=b64encode(data).decode())
                assert user.get("/files/" + result["id"]).content == data
                sender.write(endpoint, {413}, name="over.txt", client_id=key(), content=b64encode(data+b"a").decode())
            admin.write(path="/admin/defaults", **{**admin.read("/admin/defaults"), "upload_kib": 1})
            assert user.get("/files/" + result["id"]).content == data
            print("PASS 1537 KiB round trips, one-byte overflow, assistant and group limits")
            user.write(files, {413}, name="text.txt", client_id=key(),
                       content=b64encode(b"a"*1025).decode())
            admin.write(quota, quota_mib=None, previous=-1, reason="取消例外")
            user.write(files, {413}, **{**upload, "client_id":key()})
            print("PASS inherited default, exemption, upload limit, stale edits, mobile settings and monitor")
        finally:
            admin.write(path, **{**original, "policy_version":admin.read(path)["policy_version"]})


if __name__ == "__main__":
    run()
