"""Chrome controls and diagnostics against the disposable QA instance."""
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright

from admin_agents_api import qa_origin
from api_smoke import check, credentials
from browser_smoke import assert_width, button, register


def run():
    origin = qa_origin()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1360, "height": 830})
        errors = []
        page.on("pageerror", lambda _: errors.append("page error"))
        page.set_default_timeout(12000)
        register(page, origin, credentials())
        button(page, "助手")
        button(page, "注册助手")
        name = "测试运营助手"
        page.get_by_label("助手名称").fill(name)
        button(page, "确认注册")
        token = page.locator("code.token").text_content()
        assert token
        with page.expect_request("**/api/v1/agent/check") as probe:
            button(page, "鉴权自检")
        assert "cookie" not in probe.value.all_headers()
        page.get_by_text("鉴权通过，助手身份一致。", exact=True).wait_for()
        button(page, "我已保存")
        button(page, "暂停助手")
        page.get_by_role("button", name="恢复助手").wait_for()
        with httpx.Client(base_url=origin + "/api/v1", trust_env=False,
                          headers={"Authorization": "Bearer " + token}) as agent:
            check(agent.get("/agent/profile"), {403})
            button(page, "恢复助手")
            page.get_by_role("button", name="暂停助手").wait_for()
            check(agent.get("/agent/profile"))
            page.get_by_text("访问权限", exact=True).click()
            send = page.get_by_role("checkbox", name="主动发信")
            send.uncheck()
            button(page, "保存权限")
            page.get_by_text("权限已保存", exact=True).wait_for()
            data = {"body": "诊断不应泄露消息正文", "client_id": str(uuid4())}
            check(agent.post("/agent/messages", json=data), {403})
            send.check()
            with page.expect_response("**/manage") as changed:
                button(page, "保存权限")
            assert changed.value.ok
            check(agent.post("/agent/messages", json=data))
            print("PASS auth probe, pause, resume and scope enforcement")

            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_text("接入诊断与请求记录", exact=True).click()
            page.locator(".agentRequest").first.wait_for()
            field = page.get_by_label("自检令牌")
            field.fill("bad_test_value")
            button(page, "鉴权自检")
            page.get_by_text("HTTP 401", exact=False).first.wait_for()
            assert field.input_value() == ""
            button(page, "刷新记录")
            panel = page.locator(".agentTools")
            content = panel.inner_text()
            if token in content or "bad_test_value" in content or data["body"] in content:
                raise AssertionError("Diagnostics exposed sensitive material")
            assert not page.locator(".agentRequest").filter(has_text="TOKEN_FORMAT").count()
            assert_width(page)
            assert page.request.get(origin + "/api/v1/me").ok
            print("PASS diagnostic traces, malformed credential guidance and user session isolation")

            button(page, "归档助手")
            button(panel, "取消")
            check(agent.get("/agent/profile"))
            button(page, "归档助手")
            with page.expect_response("**/manage") as archived:
                button(page, "确认归档")
            assert archived.value.ok
            check(agent.get("/agent/profile"), {401, 403})
            expect(page.get_by_role("button", name=name)).to_have_count(0)
            assert not page.request.get(origin + "/api/v1/agents").json()
        assert not errors
        browser.close()
        print("PASS mobile archive confirmation and credential invalidation")


if __name__ == "__main__":
    run()
