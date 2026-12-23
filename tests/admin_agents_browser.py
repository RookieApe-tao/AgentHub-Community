"""Browser acceptance for a disposable local Compose project named agenthubqa."""
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright

from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import check, credentials
from browser_smoke import assert_width, button, register


def appeal_flow(browser, console, origin, user):
    console.locator("nav").get_by_role("button", name="用户管理").click()
    console.locator(".tools input").fill(user["id"])
    row = console.locator("tbody tr").filter(has_text=user["id"])
    button(row, "封号")
    console.locator("#ban").fill("测试申诉复核")
    with console.expect_response("**/users/" + user["id"]) as ban:
        button(console, "确认执行")
    assert ban.value.ok

    mobile = browser.new_page(viewport={"width": 390, "height": 844},
                              is_mobile=True, has_touch=True)
    mobile.set_default_timeout(12000)
    mobile.goto(origin)
    button(mobile, "封号申诉")

    def status():
        mobile.get_by_label("用户 ID", exact=True).fill(user["id"])
        mobile.get_by_label("密码", exact=True).fill(user["password"])
        with mobile.expect_response("**/appeals/status") as response:
            button(mobile, "查询状态")
        assert response.value.ok

    status()
    note = "测试期间账号受限，请协助复核并恢复使用。"
    mobile.get_by_label("申诉内容").fill(note)
    with mobile.expect_response("**/api/v1/appeals") as submitted:
        button(mobile, "提交申诉")
    assert submitted.value.ok
    assert_width(mobile)
    console.locator("nav").get_by_role("button", name="申诉复核").click()
    record = console.locator("#appeals tbody tr").filter(has_text=user["id"])
    expect(record).to_contain_text(note)
    button(record, "复核")
    reply = "已完成账号复核，恢复正常使用。"
    console.locator("#appealReply").fill(reply)
    with console.expect_response("**/admin/appeals/*") as decision:
        button(console, "批准解封")
    assert decision.value.ok
    mobile.reload()
    button(mobile, "封号申诉")
    status()
    mobile.get_by_text(reply, exact=False).last.wait_for()
    assert_width(mobile)
    mobile.close()
    print("PASS mobile appeal, operator approval and reply visibility")


def check_guide(page, origin, token):
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
    page.bring_to_front()
    button(page, "复制接入教程")
    page.get_by_role("button", name="已复制教程").wait_for()
    guide = page.get_by_label("接入教程", exact=True).input_value()
    copied = page.evaluate("navigator.clipboard.readText()")
    if token in guide or token in copied:
        raise AssertionError("Credential in setup guide")
    # Windows may use CRLF on the clipboard and LF in textarea values.
    if guide.splitlines() != copied.splitlines():
        raise AssertionError("Clipboard text differs from the displayed tutorial")
    for path in [origin + "/api/v1", "/agent/profile", "/agent/guide", "guide_version", "owner_id", "sender_type", "/agent/discovery", "discovery_version", "sync_interval_seconds", "reply_by", "/agent/tasks/{id}/tool",
                 "/agent/tasks/{id}/files/{fid}", "/agent/inbox/ack",
                 "/agent/messages", "/agent/groups/reply", "/agent/tasks/{id}/claim",
                 "/agent/tasks/{id}/renew", "/agent/tasks/{id}/events",
                 "/agent/approvals/{approval_id}/consume"]:
        assert path in guide, path
    assert "agenthub_watch.py" not in guide
    expect(page.locator(".guide a[download]")).to_have_count(0)
    button(page, "复制能力检测")
    expect(page.locator(".guide [role=status]")).to_have_text("已复制检测提示词")
    prompt = page.get_by_label("能力检测提示词", exact=True).input_value()
    assert prompt.splitlines() == page.evaluate("navigator.clipboard.readText()").splitlines()
    assert token not in prompt and origin not in prompt and "Authorization" not in prompt
    for phrase in ["原助手", "最短间隔", "错峰", "不调用大模型", "不要修改配置", "官方支持", "未知", "guide_version", "sender_id"]:
        assert phrase in prompt, phrase
    button(page, "复制接入教程")
    expect(page.get_by_label("接入教程", exact=True)).to_have_value(guide)
    expect(page.locator(".guide [role=status]")).to_have_text("已复制教程")
    assert guide.splitlines() == page.evaluate("navigator.clipboard.readText()").splitlines()
    print("PASS guide and capability check copy, switching and credential isolation")


def run():
    origin = qa_origin()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_context(viewport={"width": 1360, "height": 830}).new_page()
        errors = []
        page.on("pageerror", lambda _err: errors.append("page error"))
        page.set_default_timeout(12000)
        root, user = credentials(), credentials()
        register(page, origin, root)
        button(page, "设置")
        expect(page.get_by_text("用户管理", exact=True)).to_have_count(0)
        console = page.context.new_page()
        console.on("pageerror", lambda _err: errors.append("operator page error"))
        console.set_default_timeout(12000)
        console.goto(admin_origin())
        expect(console.get_by_text("注册账号", exact=True)).to_have_count(0)
        console.get_by_label("管理员账号").fill(operator()["id"])
        secret = console.get_by_label("密码", exact=True)
        secret.wait_for()
        try:
            secret.fill(operator()["password"])
        except Exception:
            raise RuntimeError("Could not fill operator login") from None
        with httpx.Client(base_url=origin + "/api/v1", trust_env=False) as target:
            check(target.post("/register", json=user))
            bot = check(target.post("/agents", json={"name": "验收助手"}))["agent"]["id"]
            sample = "验收专用消息" + uuid4().hex
            check(target.post(f"/agents/{bot}/messages", json={
                "body": sample, "client_id": str(uuid4())
            }))
            button(console, "登录后台")
            console.locator("nav").get_by_role("button", name="用户管理").click()
            console.locator(".tools input").fill(user["id"])
            row = console.locator("tbody tr").filter(has_text=user["id"])
            expect(row).to_have_count(1)
            button(row, "封号")
            console.locator("dialog input:visible,dialog textarea:visible").fill("验收临时封号")
            button(console, "确认执行")
            button(row, "解封")
            check(target.get("/me"), {401})
            button(console, "确认执行")
            row.get_by_role("button", name="封号", exact=True).wait_for()
            login = {"id": user["id"], "password": user["password"]}
            check(target.post("/login", json=login))
            button(row, "注销会话")
            with console.expect_response("**/logout") as revoked:
                button(console, "确认执行")
            assert revoked.value.ok
            check(target.get("/me"), {401})
            console.locator("nav").get_by_role("button", name="操作审计").click()
            expect(console.locator("tbody tr").filter(has_text=user["id"])).to_have_count(3)
            console.locator("nav").get_by_role("button", name="内容审核").click()
            console.get_by_placeholder("完整账号").fill(user["id"])
            console.get_by_label("审核原因").fill("测试授权范围")
            button(console, "查询记录")
            expect(console.locator("#records")).to_contain_text(sample)
            console.get_by_placeholder("完整账号").fill("")
            expect(console.locator("#records")).to_be_empty()
            print("PASS operator content review and clearing results after scope change")
        appeal_flow(browser, console, origin, user)
        button(console, "退出登录")
        console.get_by_role("button", name="登录后台").wait_for()
        assert page.request.get(origin + "/api/v1/me").json()["id"] == root["id"]
        console.close()
        print("PASS isolated console, disable, restore, sign-out and audit")
        page.goto(origin)
        button(page, "设置")
        button(page, "修改密码")
        new = credentials()["password"]
        page.get_by_label("当前密码", exact=True).fill(root["password"])
        page.get_by_label("新密码", exact=True).fill(new)
        page.get_by_label("确认新密码", exact=True).fill(new)
        with page.expect_response("**/api/v1/password") as saved:
            button(page, "保存密码")
        assert saved.value.ok
        page.reload()
        button(page, "助手")
        button(page, "注册助手")
        page.get_by_label("助手名称").fill("今日助理")
        button(page, "确认注册")
        token = page.locator("code").first.text_content()
        assert token
        button(page, "我已保存")
        check_guide(page, origin, token)
        button(page, "发消息")
        text = "查看运行情况"
        page.get_by_placeholder("输入消息…").fill(text)
        with page.expect_response(lambda r: r.request.method == "POST" and
                                  r.url.endswith("/messages")) as message:
            button(page, "发送")
        assert message.value.ok
        print("PASS password change, registration, user message")
        with httpx.Client(base_url=origin + "/api/v1", trust_env=False,
                          headers={"Authorization": "Bearer " + token}) as agent:
            inbox = check(agent.get("/agent/inbox"))["items"]
            assert len(inbox) == 1 and inbox[0]["body"] == text
            check(agent.post("/agent/inbox/ack", json={"event_ids": [inbox[0]["id"]]}))
            reply = "已收到请求，服务正常。"
            check(agent.post("/agent/messages", json={"body": reply, "client_id": str(uuid4())}))
            page.get_by_text(reply, exact=True).last.wait_for()
            button(page, "助手")
            page.get_by_role("button", name="今日助理").first.click()
            button(page, "轮换令牌")
            button(page, "确认轮换")
            new_token = page.locator("code").first.text_content()
            assert new_token and new_token != token
            check(agent.get("/agent/inbox"), {401, 403})
            button(page, "我已保存")
            button(page, "吊销令牌")
            with page.expect_response("**/revoke") as revoke:
                button(page, "确认吊销")
            assert revoke.value.ok
            agent.headers["Authorization"] = "Bearer " + new_token
            check(agent.get("/agent/inbox"), {401, 403})
        assert_width(page)
        assert not errors
        browser.close()
        print("PASS agent reply, rotation, revocation, page checks")


if __name__ == "__main__":
    run()
