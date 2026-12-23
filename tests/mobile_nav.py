"""Exercise mobile navigation using a real pending approval on disposable QA."""
from contextlib import ExitStack
from playwright.sync_api import expect, sync_playwright
from admin_agents_api import qa_origin
from collaboration_api import ACTION, Fixture, event, key
from browser_smoke import assert_width


def run():
    root = qa_origin()
    with ExitStack() as stack, sync_playwright() as pw:
        f = Fixture(stack, root)
        task = f.a.write("/tasks", title="审批提醒测试", agent_id=f.xid, client_id=key())["id"]
        lease = f.x.write(f"/agent/tasks/{task}/claim", client_id=key())["lease_id"]
        event(f.x, task, lease, "need_approval", action=ACTION)
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 320,"height": 680})
        assert page.request.post(root+"/api/v1/login", data={
            "id": f.alice["id"], "password": f.alice["password"]}).ok
        page.goto(root)
        nav = page.get_by_role("navigation", name="工作台导航")
        more = nav.get_by_role("button", name="更多", exact=True)
        sheet = page.get_by_role("dialog", name="更多")
        expect(nav.locator("button")).to_have_text(["会话","通讯录","助手","任务","更多"])
        expect(more.locator("i")).to_be_visible()
        assert min(nav.locator("button").evaluate_all("els=>els.map(b=>b.offsetWidth)")) >= 60
        more.click()
        expect(sheet).to_contain_text("1 项待审批")
        page.keyboard.press("Escape")
        expect(sheet).to_have_count(0)
        more.click()
        page.mouse.click(10,10)
        expect(sheet).to_have_count(0)
        more.click()
        sheet.get_by_role("button",name="审批",exact=True).click()
        expect(page.get_by_role("heading",name="审批中心")).to_be_visible()
        assert_width(page)
        more.click()
        page.set_viewport_size({"width": 1280,"height": 840})
        expect(sheet).to_have_count(0)
        expect(nav.locator("button")).to_have_count(7)
        browser.close()
        print("PASS five tabs, approval indicator, dismiss and switch to desktop")


if __name__ == "__main__":
    run()
