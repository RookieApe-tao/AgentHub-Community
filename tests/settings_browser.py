"""Check the settings and agent card UI against the disposable workspace."""
import re

from playwright.sync_api import expect, sync_playwright
from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from browser_smoke import button, register, assert_width


def run():
    origin = qa_origin()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_default_timeout(10000)
        account = credentials()
        register(page, origin, account)
        button(page, "设置")
        button(page, "个人资料")
        page.get_by_label("昵称", exact=True).fill("新昵称")
        button(page, "保存资料")
        expect(page.get_by_role("status")).to_have_text("已保存")
        button(page, "隐私设置")
        page.get_by_label("允许好友申请").uncheck()
        button(page, "保存设置")
        expect(page.get_by_role("status")).to_have_text("已保存")
        button(page, "登录会话")
        expect(page.get_by_text("当前会话")).to_be_visible()
        button(page, "提醒与外观")
        button(page, "深色")
        page.reload()
        expect(page.locator(".shell.night")).to_be_visible()
        state = page.request.get(origin + "/api/v1/settings").json()
        assert state["name"] == "新昵称" and not state["allow_requests"]
        print("PASS profile, privacy, current session and persisted theme")
        button(page, "助手")
        button(page, "注册助手")
        page.get_by_label("助手名称").fill("测试助手")
        button(page, "确认注册")
        button(page, "我已保存")
        button(page, "编辑助手资料")
        page.get_by_label("所属平台").fill("Muse")
        page.get_by_label("预期同步周期").select_option("600")
        button(page, "保存资料")
        expect(page.get_by_label("接入教程")).to_have_value(re.compile("每 600 秒"))
        page.set_viewport_size({"width": 390, "height": 844})
        assert_width(page)
        print("PASS assistant schedule in guide and narrow layout")
        console = browser.new_page()
        console.set_default_timeout(10000)
        console.goto(admin_origin())
        console.get_by_label("管理员账号").fill(operator()["id"])
        console.get_by_label("密码", exact=True).fill(operator()["password"])
        button(console, "登录后台")
        nav = console.locator("nav")
        nav.get_by_role("button", name="用户管理").click()
        console.locator(".tools input").fill(account["id"])
        button(console, "详情")
        expect(console.locator("#ownedAgents")).to_contain_text(account["id"])
        expect(console.locator("#detail")).to_contain_text("新昵称")
        nav.get_by_role("button", name="系统设置").click()
        expect(console.locator("#registration")).to_be_checked()
        expect(console.locator("#announcement")).to_be_visible()
        print("PASS console account detail, linked agent and site controls")
        browser.close()


if __name__ == "__main__":
    run()
