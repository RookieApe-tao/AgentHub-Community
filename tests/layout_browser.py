"""Settings and workspace layout regression checks on disposable local services."""
from playwright.sync_api import expect, sync_playwright
from admin_agents_api import admin_origin, operator, qa_origin
from api_smoke import credentials
from browser_smoke import assert_width, button


def fits(page, selector):
    elements = page.locator(selector)
    assert elements.count()
    assert elements.evaluate_all("""els=>els.every(el=>el.scrollWidth<=el.clientWidth+1 &&
        el.getBoundingClientRect().right <= innerWidth+1 && el.getBoundingClientRect().left>=-1)"""), (
        selector, page.viewport_size)


def run():
    base, console = qa_origin(), admin_origin()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        admin = browser.new_page()
        user = browser.new_page()
        assert admin.request.post(console+"/api/v1/login",data=operator()).ok
        assert user.request.post(base+"/api/v1/register",data=credentials()).ok
        admin.goto(console+"/#settings")
        admin.wait_for_selector("#retry_seconds")
        user.goto(base)
        for width in (1360, 920, 768, 390, 320):
            for page in (admin, user):
                page.set_viewport_size({"width": width, "height": 800})
            admin.evaluate("window.scrollTo(0,0)")
            expect(admin.locator(".sidebar [aria-current]")).to_be_in_viewport()
            button(admin,"运维策略")
            expect(admin.locator("#operationsForm h2").first).to_be_in_viewport()
            expect(admin.locator(".settingsJump [aria-current]")).to_have_attribute("aria-label","运维策略")
            fits(admin,".settingsJump, .settingsSection, .settingsSection .formGrid, .settingsSection button")
            heights=admin.locator(".settingsSection .formActions .btn").evaluate_all(
                "els=>els.map(e=>e.getBoundingClientRect().height)")
            assert len(set(heights))==1,heights
            button(admin,"站点维护")
            assert_width(admin)
            if width<=780 and user.locator(".detail").count():
                button(user,"返回")
            button(user,"设置")
            fits(user,"nav,nav button")
            button(user,"个人资料")
            user.wait_for_selector("input[name=signature]")
            fits(user,".preferencesPanel,.profileHeading,.preferencesPanel button")
            if width<=780:
                button(user,"返回")
            button(user,"提醒与外观")
            button(user,"深色")
            expect(user.locator(".shell.night")).to_be_visible()
            fits(user,".preferencesPanel,.themeChoice,.themeChoice button,.alertChoices")
            button(user,"浅色")
            assert_width(user)
            print("PASS settings layout", width, flush=True)
        browser.close()


if __name__=="__main__":
    run()
