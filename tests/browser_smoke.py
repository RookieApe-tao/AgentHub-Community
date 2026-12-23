"""Run with python tests/browser_smoke.py --test-db against a disposable instance."""
from playwright.sync_api import expect, sync_playwright

from api_smoke import credentials, test_origin


def button(page, text):
    if text in ("加好友","发起群聊","知识中心","我的收藏") and not page.get_by_role("button", name=text, exact=True).first.is_visible():
        page.get_by_role("button", name="快捷操作", exact=True).click()
    if text in ("设置","审批","指挥中心") and page.viewport_size["width"] <= 780:
        page.get_by_role("navigation", name="工作台导航").get_by_role("button", name="更多", exact=True).click()
    page.get_by_role("button", name=text, exact=True).first.click()


def register(page, origin, user):
    page.goto(origin)
    button(page, "注册账号")
    page.get_by_label("用户 ID").fill(user["id"])
    page.get_by_label("昵称").fill(user["name"])
    page.get_by_label("密码", exact=True).fill(user["password"])
    confirmation = page.get_by_label("确认密码", exact=True)
    confirmation.fill("wrong-confirmation")
    button(page, "注册并登录")
    expect(page.get_by_text("两次输入的密码不一致")).to_be_visible()
    confirmation.fill(user["confirm_password"])
    button(page, "注册并登录")
    expect(page.get_by_role("button", name="通讯录")).to_be_visible()


def assert_width(page):
    assert page.evaluate(
        "document.documentElement.scrollWidth <= window.innerWidth"
    ), f"Horizontal overflow at {page.viewport_size}"


def send(page, text):
    page.get_by_placeholder("输入消息…").fill(text)
    button(page, "发送")


def run():
    base = test_origin()
    errors = []
    with sync_playwright() as api:
        browser = api.chromium.launch(channel="chrome")
        desktop = browser.new_context(viewport={"width": 1360, "height": 830})
        mobile = browser.new_context(viewport={"width": 390, "height": 844},
                                     is_mobile=True, has_touch=True)
        a, b = desktop.new_page(), mobile.new_page()
        alice, bob = credentials(), credentials()
        for page, user in ((a, alice), (b, bob)):
            page.set_default_timeout(12000)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            register(page, base, user)
            assert_width(page)
        print("PASS registration on desktop and mobile")

        button(a, "通讯录")
        button(a, "加好友")
        a.get_by_placeholder("输入完整用户 ID").fill(bob["id"])
        button(a, "查找")
        button(a, "发送申请")
        button(b, "通讯录")
        b.get_by_role("button", name="新的朋友").first.click()
        button(b, "接受")
        button(b, "发消息")
        assert_width(b)
        a.get_by_role("button", name=bob["name"]).first.click()
        button(a, "发消息")
        print("PASS exact lookup, request and mobile acceptance")

        outgoing, incoming = "你好，手机端能收到吗？", "收到，电脑端请确认。"
        send(a, outgoing)
        expect(b.get_by_text(outgoing, exact=True).last).to_be_visible(timeout=12000)
        send(b, incoming)
        expect(a.get_by_text(incoming, exact=True).last).to_be_visible(timeout=12000)
        assert_width(a)
        assert_width(b)
        a.reload()
        a.get_by_role("button", name=bob["name"]).first.click()
        expect(a.get_by_text(outgoing, exact=True).last).to_be_visible()
        expect(a.get_by_text(incoming, exact=True).last).to_be_visible()
        print("PASS live messaging in both directions and refresh")

        button(b, "返回")
        button(b, "设置")
        if not b.get_by_role("button", name="退出登录").is_visible():
            button(b, "个人资料")
        button(b, "退出登录")
        b.get_by_role("button", name="注册账号").wait_for()
        b.reload()
        b.get_by_role("button", name="注册账号").wait_for()
        assert desktop.request.get(base + "/api/v1/me").json()["id"] == alice["id"]
        assert not errors, errors
        browser.close()
        print("PASS mobile logout, isolated desktop session, no page errors")


if __name__ == "__main__":
    run()
