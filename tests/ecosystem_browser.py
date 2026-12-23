"""No configured channels, external credentials or outbound traffic required."""
from playwright.sync_api import expect, sync_playwright
from admin_agents_api import qa_origin
from api_smoke import credentials
from browser_smoke import button, register, assert_width


def run():
    origin = qa_origin()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_default_timeout(7000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        register(page, origin, credentials())
        url = origin + "/api/v1/ecosystem"
        response = page.request.get(url)
        assert response.ok and response.json()["targets"] == []
        assert page.request.post(url + "/grant", data=dict(
            target="missing", scope="failed", enabled=True)).status == 404
        button(page, "设置")
        button(page, "工具与渠道")
        page.get_by_text("工具与外部通知", exact=True).click()
        expect(page.get_by_text("尚未配置接入项", exact=False)).to_be_visible()
        button(page, "紧急停止派发")
        expect(page.get_by_text("已停止新工具调用", exact=False)).to_be_visible()
        other = browser.new_page()
        register(other, origin, credentials())
        state = other.request.get(url).json()
        assert not state["stopped"] and not state["audit"]
        page.get_by_text("授权和执行记录", exact=False).click()
        expect(page.get_by_text("· 停止派发", exact=False)).to_be_visible()
        for width in (320,390,768,920,1360):
            page.set_viewport_size(dict(width=width, height=820))
            assert_width(page)
        button(page, "恢复派发")
        expect(page.get_by_text("· 恢复派发", exact=False)).to_be_visible()
        state = page.request.get(url).json()
        assert not state["stopped"] and len(state["audit"]) == 2 and not errors
        browser.close()
        print("PASS stop, resume, audit, account isolation and five widths")


if __name__ == "__main__":
    run()
