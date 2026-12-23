"""Desktop and mobile command center, with live agent traffic on disposable QA."""
from contextlib import ExitStack

from playwright.sync_api import expect, sync_playwright

from admin_agents_api import qa_origin
from browser_smoke import assert_width, button
from collaboration_api import Fixture, event, key
from collaboration_browser import posted


def assert_center_width(page):
    """Check the document and the command center's own scroll container."""
    assert_width(page)
    center = page.locator(".centerPage")
    assert center.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), (
        f"Command center content overflows its scroller at {page.viewport_size}"
    )


def run():
    origin = qa_origin()
    expect.set_options(timeout=15000)
    with sync_playwright() as pw, ExitStack() as stack:
        fixture = Fixture(stack, origin)
        browser = pw.chromium.launch(channel="chrome")
        stack.callback(browser.close)
        errors = []
        page = browser.new_page(viewport={"width": 1360, "height": 830})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(20000)
        assert page.request.post(origin + "/api/v1/login", data={
            "id": fixture.alice["id"], "password": fixture.alice["password"]
        }).ok

        # 助手甲 is online and idle; 繁忙助手 (manual sync) already has a pending task.
        # Auto dispatch must still pick the idle assistant for the new task.
        second, second_id = fixture.agent(fixture.a, "繁忙助手")
        fixture.a.write("/agents/" + fixture.xid + "/card", name="助手甲",
                        platform="QA", capabilities="检查", poll_seconds=300)
        fixture.x.read("/agent/profile")
        second.read("/agent/profile")
        fixture.a.write("/tasks", title="已有任务", agent_id=second_id, client_id=key())
        page.goto(origin)
        button(page, "指挥中心")
        center = page.locator(".centerPage")

        expect(center.get_by_role("heading", name="指挥中心", exact=True)).to_be_visible()
        expect(center.locator(".centerMetrics .centerMetric")).to_have_count(5)
        online_card = center.locator(".centerMetric").filter(has_text="在线助手")
        expect(online_card).to_have_attribute(
            "aria-label", "在线助手 1 / 2，共 2 位助手。查看助手"
        )
        expect(center.get_by_text("今日按北京时间自然日统计", exact=True)).to_be_visible()
        expect(center.get_by_text("负载 = 待领取 + 执行中 + 待审批 + 已阻塞", exact=True)).to_be_visible()

        # The queued assistant comes before the idle one in the attention-first order.
        expect(center.locator(".centerAgent")).to_have_count(2)
        expect(center.locator(".centerAgent").first).to_contain_text("繁忙助手")
        busy = center.locator(".centerAgent").filter(has_text="繁忙助手")
        idle = center.locator(".centerAgent").filter(has_text="助手甲")
        expect(busy.locator(".centerStatus")).to_have_text("待领取")
        expect(busy).to_contain_text("已有任务")
        expect(idle.locator(".centerStatus")).to_have_text("空闲")
        expect(idle).to_contain_text("在线，当前空闲")
        assert_center_width(page)

        button(page, "新建任务")
        page.get_by_label("任务标题").fill("自动选择助手验收")
        page.locator("select[name=agent_id]").select_option("auto")
        created = posted(page, "确认派发", "/tasks")
        assert created["agent_id"] == fixture.xid
        print("PASS command center status ordering and least-loaded auto assignment", flush=True)

        task = created["id"]
        lease = fixture.x.write("/agent/tasks/" + task + "/claim", client_id=key())["lease_id"]
        event(fixture.x, task, lease, "done")
        button(page, "指挥中心")
        rate = center.locator(".centerAgent").filter(has_text="助手甲").locator(".centerRate")
        expect(rate).to_contain_text("全历史成功率")
        expect(rate).to_contain_text("100%")
        center.locator(".centerEvent").filter(has_text=created["title"]).first.click()
        expect(page.locator("main h2").first).to_have_text(created["title"])

        page.set_viewport_size({"width": 390, "height": 844})
        # Detail views opened from the center return directly to it, not to chat.
        back_to_center = page.get_by_role("button", name="返回指挥中心", exact=True)
        expect(back_to_center).to_be_visible()
        back_to_center.click()
        expect(center.get_by_role("heading", name="指挥中心", exact=True)).to_be_visible()
        expect(back_to_center).to_have_count(0)
        assert_center_width(page)

        # Entering through the bottom nav keeps the usual return-to-list behavior.
        button(page, "任务")
        expect(page.locator(".workside").get_by_role("heading", name="任务中心", exact=True)).to_be_visible()
        expect(back_to_center).to_have_count(0)
        task_entry = page.locator(".workside .entry").filter(has_text=created["title"])
        expect(task_entry).to_be_visible()
        task_entry.click()
        expect(page.locator("main.workmain h2").first).to_have_text(created["title"])
        expect(back_to_center).to_have_count(0)
        button(page, "返回")
        expect(task_entry).to_be_visible()
        expect(page.locator(".centerPage")).to_have_count(0)
        expect(page.locator(".workside").get_by_role("heading", name="任务中心", exact=True)).to_be_visible()
        assert not page.locator(".shell").evaluate("el => el.classList.contains('detail')")
        button(page, "指挥中心")
        expect(center.get_by_role("heading", name="指挥中心", exact=True)).to_be_visible()
        assert_center_width(page)

        # Assistant detail and approvals both expose the explicit center return control.
        center.locator(".loadName").filter(has_text="助手甲").click()
        expect(page.get_by_role("heading", name="助手资料")).to_be_visible()
        expect(back_to_center).to_be_visible()
        back_to_center.click()
        expect(center.get_by_role("heading", name="指挥中心", exact=True)).to_be_visible()
        expect(back_to_center).to_have_count(0)
        button(page, "查看审批")
        expect(page.get_by_role("heading", name="审批中心")).to_be_visible()
        expect(back_to_center).to_be_visible()
        back_to_center.click()
        expect(center.get_by_role("heading", name="指挥中心", exact=True)).to_be_visible()
        expect(back_to_center).to_have_count(0)
        assert_center_width(page)
        assert not errors, errors
        print("PASS today metric, activity/assistant drilldown, return to center, and bottom-nav task return")


if __name__ == "__main__":
    run()
