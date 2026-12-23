"""Serial, disposable QA only. Temporarily enables site maintenance."""
from contextlib import ExitStack
from playwright.sync_api import expect, sync_playwright

from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from browser_smoke import assert_width
from collaboration_api import Client


def run():
    with ExitStack() as stack:
        site, console = qa_origin(), admin_origin()

        def client(origin, **headers):
            return stack.enter_context(Client(base_url=origin + "/api/v1",
                headers={"Origin": origin, **headers}, trust_env=False, timeout=30))

        admin, user = client(console), client(site)
        path = "/admin/branding"
        admin.read(path, {401, 403})
        admin.write("/login", **operator())
        initial = admin.read(path)
        assert not initial.pop("logo_png") and not initial["maintenance"]
        admin.write(path, {422}, **initial, logo_rgba="invalid")
        for invalid in ("http://example.org", "https://user@example.org", "https://example.org/?key=x",
                        "https://example.org:65536", "https://example.org/unexpected"):
            admin.write(path, {422}, **{**initial, "agent_api_base": invalid})
        user.write("/register", **credentials())
        issued = user.write("/agents", name="QA")
        bot = client(site, Authorization="Bearer " + issued["token"])
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome")
                def page(origin, account, suffix=""):
                    tab = browser.new_page(viewport={"width":390, "height":844})
                    tab.context.add_cookies([dict(name=k,value=v,url=origin) for k,v in account.cookies.items()])
                    tab.goto(origin + suffix, wait_until="domcontentloaded", timeout=60000)
                    return tab

                panel = page(console, admin, "/#settings")
                panel.fill("#agentApiBase", "https://agent.example.org/")
                panel.fill("#siteName", "测试工作台")
                panel.fill("#maintenanceMessage", "QA 升级中")
                icon = panel.locator(".defaultLogo").screenshot()
                panel.set_input_files("#siteLogo", dict(name="icon.png", mimeType="image/png", buffer=icon))
                expect(panel.locator("img.siteLogo")).to_be_visible()
                panel.click("#identityForm button[type=submit]")
                expect(panel.locator("#identityStatus")).to_have_text("站点设置已保存")
                assert_width(panel)
                admin.write(path, {409}, **initial)
                assert not user.read("/branding")["maintenance_message"]
                assert user.read("/branding")["agent_api_base"] == "https://agent.example.org/api/v1"
                home = page(site, user)
                expect(home.locator(".side h2")).to_have_text("测试工作台")
                expect(home).to_have_title("测试工作台 · 个人工作区")
                home.wait_for_function("document.querySelector('img.brand')?.naturalWidth === 96")
                assert_width(home)
                panel.check("#maintenance")
                panel.click("#identityForm button[type=submit]")
                panel.click("#cancel")
                assert user.read("/me")
                panel.click("#identityForm button[type=submit]")
                panel.click("#confirm")
                expect(panel.locator("#identityForm .badge")).to_have_text("维护中")
                expect(home.locator(".maintenance")).to_contain_text("QA 升级中", timeout=45000)
                assert_width(home)
                assert bot.get("/agent/inbox").status_code == 503
                assert user.get("/me").status_code == 503
                assert user.read("/health")["status"] == "ok"
                panel.uncheck("#maintenance")
                panel.click("#identityForm button[type=submit]")
                panel.click("#confirm")
                expect(panel.locator("#identityForm .badge")).to_have_text("正常服务")
                expect(home.locator(".side h2")).to_have_text("测试工作台", timeout=45000)
                assert user.read("/me") and bot.read("/agent/profile")
                browser.close()
                print("PASS logo and name, stale update, maintenance cancellation, 503, automatic session recovery")
        finally:
            initial["site_version"] = admin.read(path)["site_version"]
            admin.write(path, **initial, logo_rgba="")


if __name__ == "__main__":
    run()
