"""Two devices, a peer, WebSocket negotiation and HTTP fallback in disposable QA."""
from playwright.sync_api import expect, sync_playwright
from api_smoke import credentials
from admin_agents_api import qa_origin
from browser_smoke import send,button


def run():
    root=qa_origin()
    expect.set_options(timeout=20000)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="chrome")
        a,b,c=[browser.new_page() for _ in range(3)]
        first,second=credentials(),credentials()
        def post(p,url,data):
            assert p.request.post(root+"/api/v1/"+url,data=data).ok
        post(a,"register",first)
        post(b,"register",second)
        post(c,"login",dict(id=first["id"],password=first["password"]))
        post(a,"friends/"+second["id"],{"action":"request"})
        post(b,"friends/"+first["id"],{"action":"accept"})
        frames=[]
        a.on("websocket",lambda ws:ws.on("framereceived",lambda f:frames.append(f)))
        for p,user in ((a,second),(b,first),(c,second)):
            p.goto(root)
            p.locator(".side .entry").filter(has_text=user["name"]).click()
            expect(p.locator(".write textarea")).to_be_visible()
        a.locator(".write textarea").fill("异地草稿")
        expect(c.locator(".write textarea")).to_have_value("异地草稿")
        assert frames
        assert b.locator(".write textarea").input_value()==""
        a.context.set_offline(True)
        send(b,"离线补收")
        a.context.set_offline(False)
        expect(a.locator("article").filter(has_text="离线补收")).to_have_count(1)
        a.reload()
        a.locator(".side .entry").filter(has_text=second["name"]).click()
        expect(a.locator(".write textarea")).to_have_value("异地草稿")
        send(a,"测试清空")
        expect(c.locator(".write textarea")).to_have_value("")
        expect(a.locator("article").filter(has_text="离线补收")).to_have_count(1)
        c.add_init_script("window.WebSocket=undefined")
        c.reload()
        c.locator(".side .entry").filter(has_text=second["name"]).click()
        send(b,"轮询回退")
        expect(c.locator("article").filter(has_text="轮询回退")).to_have_count(1)
        button(a,"表情和快捷回复")
        a.get_by_placeholder("新建快捷回复").fill("同步短语")
        button(a,"添加")
        button(c,"表情和快捷回复")
        expect(c.get_by_role("button",name="同步短语",exact=True)).to_be_visible()
        for tab in (a,c):
            tab.keyboard.press("Escape")
            button(tab,"设置")
            button(tab,"提醒与外观")
        button(a,"深色")
        expect(c.locator(".shell")).to_have_class("shell detail night")
        assert "night" not in b.locator(".shell").get_attribute("class")
        print("PASS replies and appearance synced between devices",flush=True)
        print("PASS authenticated WebSocket, owner-only drafts, reconnect and polling fallback",flush=True)
        browser.close()


if __name__=="__main__":
    run()
