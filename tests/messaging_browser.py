"""Chrome acceptance for private chat across two accounts and three devices."""
from playwright.sync_api import expect, sync_playwright

from api_smoke import credentials, test_origin
from browser_smoke import assert_width, button, send


def run():
    base = test_origin()
    alice, bob = credentials(), credentials()
    expect.set_options(timeout=20000)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        a = browser.new_page(viewport={"width": 1340, "height": 860})
        b, c = (browser.new_page(viewport={"width": 390, "height": 840},
                                 is_mobile=True, has_touch=True) for _ in range(2))
        for page in [a, b, c]:
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.set_default_timeout(20000)

        def post(page, path, body):
            response = page.request.post(base + "/api/v1/" + path, data=body)
            assert response.ok, (path, response.status)

        post(a, "register", alice)
        post(b, "register", bob)
        post(c, "login", {"id": bob["id"], "password": bob["password"]})
        post(a, "friends/" + bob["id"], {"action": "request"})
        post(b, "friends/" + alice["id"], {"action": "accept"})
        for page in [a, b, c]:
            page.goto(base)

        def chat(page):
            return page.locator(".side .entry").filter(has_text=alice["name"])

        expect(chat(b)).to_be_visible()
        expect(chat(c)).to_be_visible()
        a.locator(".side .entry").filter(has_text=bob["name"]).click()
        message = "跨端同步验收"
        send(a, message)
        for page in [b, c]:
            expect(chat(page).locator("b")).to_have_text("1")
        chat(b).click()
        expect(b.get_by_text(message, exact=True)).to_be_visible()
        expect(chat(c).locator("b")).to_have_count(0)
        expect(a.locator(".messageFooter .readStamp")).to_contain_text("已读")
        for page in (a, b):
            bubble = page.locator("article .bubbleText")
            assert bubble.locator("button").count() == 0
            footer = page.locator("article .messageFooter")
            assert footer.bounding_box()["y"] >= bubble.bounding_box()["y"] + bubble.bounding_box()["height"] - 1
            centers = footer.locator("button, .readStamp").evaluate_all(
                "els=>els.map(e=>{const r=e.getBoundingClientRect();return r.y+r.height/2})")
            assert len(centers) == 3 and max(centers)-min(centers) < 2
        button(b, "静音")
        expect(b.get_by_role("button", name="取消静音")).to_be_visible()
        expect(chat(c).locator("svg.lucide-bell-off")).to_be_visible()
        print("PASS unread, read cursor and mute on two mobile sessions", flush=True)

        b.get_by_title("收藏消息").first.click()
        expect(b.get_by_title("取消收藏")).to_be_visible()
        button(c, "我的收藏")
        expect(c.get_by_text(message, exact=True)).to_be_visible()
        c.get_by_title("取消收藏").click()
        expect(b.get_by_title("收藏消息")).to_be_visible()
        button(c, "返回")
        print("PASS saved message and unsave sync", flush=True)

        payload = "附件验收".encode()
        a.locator('input[type="file"]').set_input_files({
            "name": "receipt.txt", "mimeType": "text/plain", "buffer": payload,
        })
        link = b.get_by_role("link", name="receipt.txt")
        expect(link).to_be_visible()
        with b.expect_download() as download:
            link.click()
        assert download.value.path().read_bytes() == payload
        send(b, "已收到文件")
        expect(a.get_by_text("已收到文件", exact=True)).to_be_visible()
        assert_width(a)
        assert_width(b)
        assert not errors, errors
        browser.close()
        print("PASS attachment bytes, mobile reply, no page errors")


if __name__ == "__main__":
    run()
