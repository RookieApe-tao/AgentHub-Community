"""Desktop recovery code, mobile reset, session revocation and per-account throttling."""
import secrets

from playwright.sync_api import expect, sync_playwright

from api_smoke import credentials, test_origin
from browser_smoke import assert_width, button, register


def run():
    origin = test_origin()
    user = credentials()
    password = "Qa!" + secrets.token_hex(12)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        desktop = browser.new_page(viewport={"width": 1360, "height": 830})
        mobile = browser.new_page(viewport={"width": 390, "height": 844},
                                  is_mobile=True, has_touch=True)
        for page in (desktop, mobile):
            page.set_default_timeout(12000)
            page.on("pageerror", lambda err: errors.append(str(err)))
        register(desktop, origin, user)
        button(desktop, "设置")
        button(desktop, "修改密码")
        desktop.get_by_label("验证当前密码").fill(user["password"])
        button(desktop, "生成恢复码")
        code = desktop.locator("section").filter(has_text="只显示一次").locator("code").last.inner_text()
        assert len(code) == 32
        assert_width(desktop)
        button(desktop, "我已保存")
        print("PASS desktop one-time recovery code")
        mobile.goto(origin)
        button(mobile, "忘记密码")
        form = mobile.locator(".authPane form:visible")
        form.get_by_label("账号 ID").fill(user["id"])
        form.get_by_label("一次性恢复码").fill(code)
        form.get_by_label("新密码", exact=True).fill(password)
        form.get_by_label("确认新密码").fill(password)
        assert_width(mobile)
        button(mobile, "重置密码")
        expect(mobile.get_by_text("密码已重置", exact=False)).to_be_visible(timeout=15000)
        assert desktop.request.get(origin + "/api/v1/me").status == 401
        mobile.get_by_label("用户 ID").fill(user["id"])
        mobile.get_by_label("密码", exact=True).fill(password)
        button(mobile, "登录")
        expect(mobile.get_by_role("button",name="通讯录")).to_be_visible(timeout=15000)
        assert_width(mobile)
        print("PASS mobile reset, invalidated old sessions, successful new login")
        request = dict(id=user["id"], code=code, new_password=password, confirm_password=password)
        # Only retry the consumed code on this disposable identity (IP quota is 30).
        for attempt in range(6):
            response = mobile.request.post(origin + "/api/v1/recovery/reset", data=request)
            assert response.status == (429 if attempt == 5 else 400), response.status
        assert int(response.headers["retry-after"]) > 0
        assert not errors, errors
        browser.close()
        print("PASS consumed code refused, per-identity rate limit and Retry-After")


if __name__ == "__main__":
    run()
