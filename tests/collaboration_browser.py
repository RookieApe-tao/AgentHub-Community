"""Real browser + HTTP agent loop for mixed groups, discussions, tasks and approvals."""
from contextlib import ExitStack

from playwright.sync_api import expect, sync_playwright

from admin_agents_api import qa_origin
from browser_smoke import assert_width, button
from collaboration_api import ACTION, Fixture, answer, event, key, requests


def posted(page, label, suffix):
    with page.expect_response(lambda r: r.request.method == "POST" and
                             r.url.endswith(suffix)) as response:
        button(page, label)
    assert response.value.ok, (suffix, response.value.status)
    return response.value.json()


def run():
    base = qa_origin()
    with sync_playwright() as playwright, ExitStack() as stack:
        f = Fixture(stack, base)
        browser = playwright.chromium.launch(channel="chrome")
        stack.callback(browser.close)
        errors = []

        def session(user, width, height):
            page = browser.new_page(viewport={"width": width, "height": height})
            page.on("pageerror", lambda _: errors.append("page error"))
            page.set_default_timeout(15000)
            assert page.request.post(base + "/api/v1/login", data={
                "id": user["id"], "password": user["password"]
            }).ok
            page.goto(base)
            return page

        a = session(f.alice, 1360, 830)
        b = session(f.bob, 390, 844)
        button(a, "发起群聊")
        a.get_by_label("群名称").fill("资源规划")
        a.locator(f'input[value="{f.bob["id"]}"]').check()
        a.get_by_role("checkbox",name="助手甲").check()
        group = posted(a, "创建群聊", "/groups")
        b.get_by_role("button", name="资源规划").first.click()
        posted(b, "接受邀请", "/accept")
        button(b, "群成员")
        button(b, "添加成员")
        b.get_by_role("checkbox",name="助手乙").check()
        posted(b, "确认添加", "/members")
        assert_width(b)
        button(a, "提及助手")
        a.get_by_role("button", name="@助手甲").first.click()
        button(a, "完成")
        a.get_by_placeholder("输入群消息…").fill("请查看资源")
        posted(a, "发送", "/messages")
        answer(f.x, "mention", "已经检查。")
        assert not requests(f.y)
        a.get_by_text("已经检查。", exact=True).last.wait_for()
        print("PASS desktop group creation, mobile acceptance, members and replies")

        button(a, "发起讨论")
        a.get_by_label("议题").fill("如何减少支出？")
        a.get_by_label("轮数").fill("1")
        a.locator('select[name="leader"]').select_option(f.xid)
        posted(a, "提交授权", "/discussions")
        posted(a, "确认授权", "/confirm")
        assert not requests(f.x) and not requests(f.y)
        if not b.get_by_placeholder("输入群消息…").is_visible():
            b.reload()
            b.get_by_role("button", name="资源规划").first.click()
        posted(b, "确认授权", "/confirm")
        assert requests(f.x) and requests(f.y)
        posted(a, "停止讨论", "/stop")
        assert not requests(f.x) and not requests(f.y)
        assert_width(a)
        assert_width(b)
        print("PASS multi-owner authorization and manual stop")

        button(a, "派任务")
        title = "采购演示资源"
        a.get_by_label("任务标题").fill(title)
        a.get_by_label("任务说明").fill("核对金额后申请批准")
        created = posted(a, "确认派发", "/tasks")
        assert created["group_id"] == group["id"] and created["agent_id"] == f.xid
        task = created["id"]
        claim_path = "/agent/tasks/" + task + "/claim"
        lease = f.x.write(claim_path, client_id=key())["lease_id"]
        approval = event(f.x, task, lease, "need_approval", action=ACTION)["approval_id"]
        button(a, "审批")
        a.get_by_role("button", name=title).first.click()
        posted(a, "批准本次操作", "/approve")
        lease = f.x.write(claim_path, client_id=key())["lease_id"]
        result = f.x.write("/agent/approvals/" + approval + "/consume",
                           action=ACTION, client_id=key(), lease_id=lease)
        assert result["execute"]
        event(f.x, task, lease, "done")
        a.reload()
        button(a, "任务")
        a.get_by_role("button", name=title).first.click()
        expect(a.locator("main")).to_contain_text("已完成", timeout=10000)
        assert not errors
        print("PASS group assignment, approval, consumption, completion and refresh")


if __name__ == "__main__":
    run()
