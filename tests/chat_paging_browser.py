"""Run after building frontend/dist. Only uses an isolated temporary SQLite site."""
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright, expect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

ROOT = Path(__file__).resolve().parents[1]


def run(temp):
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.update(DATABASE_URL="sqlite:///" + (temp / "chat.db").as_posix(),
                      AUTO_CREATE_TABLES="0", COOKIE_SECURE="0")
    import main
    from alembic import command
    from alembic.config import Config
    config = Config(str(ROOT / "backend" / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    command.upgrade(config, "head")
    from agents import AgentMessage
    dist = Path(os.environ.get("CHAT_DIST",ROOT / "frontend" / "dist"))

    @main.app.get("/download")
    def downloads():
        return FileResponse(dist / "index.html")

    main.app.mount("/", StaticFiles(directory=dist, html=True))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(main.app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width":1200,"height":760})
            page.set_default_timeout(12000)
            page.on("pageerror", lambda error: print(error))
            page.goto(origin)
            manifest = "**/downloads/SHA256SUMS.txt"
            page.route(manifest, lambda route: route.fulfill(content_type="text/html", body="<html></html>"))
            page.get_by_role("link", name="下载客户端").click()
            page.wait_for_load_state("networkidle")
            expect(page.get_by_role("status")).to_contain_text("本站暂未提供安装包")
            expect(page.locator("a[download]")).to_have_count(0)
            page.get_by_role("link", name="许可与源码").click()
            expect(page.locator("#source")).to_be_visible()
            page.unroute(manifest)
            files = ["AgentHub-0.1.5.apk", "AgentHub-0.1.1.0-x64.exe"]
            checksums = "".join("a" * 64 + "  " + file + "\n" for file in files)
            page.route(manifest, lambda route: route.fulfill(content_type="text/plain", body=checksums))
            page.goto(origin + "/download")
            expect(page.get_by_text("下载 APK")).to_be_visible()
            expect(page.get_by_text("下载 EXE")).to_be_visible()
            for file in files:
                expect(page.locator(f'a[download][href="/downloads/{file}"]')).to_have_count(1)
            def post(path, data):
                r = page.request.post(origin + "/api/v1/" + path, data=data)
                assert r.ok, (r.status, path)
                return r.json()
            post("register",dict(id="alice",name="Alice",password="test-chat-only",confirm_password="test-chat-only"))
            aid = post("agents",{"name":"Muse"})["agent"]["id"]
            with Session(main.engine) as db:
                for i in range(45):
                    db.add(AgentMessage(agent_id=aid,sender="agent",body=f"历史记录 {i:02d}",client_id=str(i)))
                db.commit()
            page.goto(origin)
            plus=page.get_by_role("button",name="快捷操作",exact=True)
            expect(plus).to_be_visible()
            expect(page.get_by_role("link", name="下载客户端")).not_to_be_visible()
            page.set_viewport_size({"width":360,"height":740})
            plus.click()
            menu=page.get_by_role("group",name="快捷操作列表")
            expect(menu).to_be_visible()
            rect=menu.bounding_box()
            assert rect["x"]>=0 and rect["x"]+rect["width"]<=360
            if os.getenv("CHAT_PREVIEW"):
                page.screenshot(path=str(Path(os.environ["CHAT_PREVIEW"])/"quick-menu.png"))
            expect(page.get_by_role("link", name="下载客户端")).to_be_visible()
            for name in ("加好友","发起群聊","知识中心","我的收藏"):
                expect(page.get_by_role("button",name=name,exact=True)).to_be_visible()
            page.keyboard.press("Escape")
            expect(plus).to_have_attribute("aria-expanded","false")
            plus.click()
            page.locator(".side h2").click()
            expect(menu).not_to_be_visible()
            page.set_viewport_size({"width":1200,"height":760})
            page.locator(".chatItem .entry").filter(has_text="Muse").click()
            articles = page.locator(".feed article")
            expect(articles).to_have_count(20)
            expect(articles.first).to_contain_text("历史记录 25")
            feed = page.locator(".feed")
            assert feed.evaluate("e=>e.scrollHeight-e.clientHeight-e.scrollTop") < 2
            for total in (40,45):
                first = articles.first.get_attribute("id")
                y = feed.evaluate("e=>{e.scrollTop=0;return e.querySelector('article').getBoundingClientRect().top}")
                expect(articles).to_have_count(total)
                assert abs(page.locator("#"+first).bounding_box()["y"]-y) < 3
            top = feed.evaluate("e=>e.scrollTop")
            post(f"agents/{aid}/messages", {"body":"阅读期间到达的新消息","client_id":"live"})
            expect(articles).to_have_count(46)
            assert abs(feed.evaluate("e=>e.scrollTop")-top)<3
            page.get_by_role("button",name="搜索聊天记录").click()
            page.get_by_label("聊天记录关键词").fill("历史记录 01")
            expect(articles).to_have_count(1)
            expect(articles.first).to_contain_text("历史记录 01")
            page.keyboard.press("Escape")
            expect(articles).to_have_count(20)
            for width in (1200,390,320):
                page.set_viewport_size({"width":width,"height":740})
                header=page.locator("main header")
                expect(header.get_by_label("助手会话")).to_be_visible()
                assert header.evaluate("e=>e.scrollWidth<=e.clientWidth")
                assert feed.evaluate("e=>e.clientHeight<e.scrollHeight")
                if os.getenv("CHAT_PREVIEW"):
                    header.screenshot(path=str(Path(os.environ["CHAT_PREVIEW"])/f"header-{width}.png"))
            page.once("dialog",lambda d:d.accept("单独的工作会话"))
            page.get_by_role("button",name="新会话").click()
            expect(page.get_by_role("button",name="重命名")).to_be_visible()
            expect(articles).to_have_count(0)
            assert header.evaluate("e=>e.scrollWidth<=e.clientWidth")
            page.get_by_label("助手会话").select_option("")
            expect(articles).to_have_count(20)
            from groups import GroupMessage, Room
            gid = post("groups", {"name":"分页测试群", "agent_ids":[aid], "user_ids":[]})["id"]
            with Session(main.engine) as db:
                for i in range(23):
                    last = GroupMessage(group_id=gid, sender="alice", author="user:alice",
                                        body=f"群消息 {i}", client_id=str(i))
                    db.add(last)
                db.flush()
                db.get(Room,gid).latest=last.id
                db.commit()
            page.goto(origin)
            page.locator(".chatItem .entry").filter(has_text="分页测试群").click()
            expect(articles).to_have_count(20)
            assert feed.evaluate("e=>e.scrollTop>0 && e.clientHeight<e.scrollHeight")
            feed.evaluate("e=>e.scrollTop=0")
            expect(articles).to_have_count(23)
            page.get_by_role("button",name="搜索聊天记录").click()
            page.get_by_label("聊天记录关键词").fill("群消息 0")
            expect(articles).to_have_count(1)
            # The default self-hosted APK has no publisher URL. Its signed-out
            # settings must still offer site switching, but never an update.
            guest = browser.new_page(user_agent="Android WebView AgentHubAndroid/0.1.5",
                                     viewport={"width": 360, "height": 740})
            guest.goto(origin)
            guest.get_by_text("更多设置", exact=True).click()
            expect(guest.get_by_role("link", name="切换站点")).to_be_visible()
            expect(guest.locator('a[href="/_agenthub/update"]')).to_have_count(0)
            back_script = "!window.dispatchEvent(new Event('agenthub-back',{cancelable:true}))"
            assert guest.evaluate(back_script)
            expect(guest.locator(".loginClient[open]")).to_have_count(0)
            guest.get_by_role("button", name="注册账号", exact=True).click()
            expect(guest.get_by_label("确认密码", exact=True)).to_be_visible()
            assert guest.evaluate(back_script)
            expect(guest.get_by_role("button", name="注册账号", exact=True)).to_be_visible()
            assert not guest.evaluate(back_script)
            guest.close()
            android = browser.new_context(
                user_agent="Android WebView AgentHubAndroid/0.1.5 AgentHubUpdates/1",
                storage_state=page.context.storage_state(), viewport={"width":390,"height":780})
            phone=android.new_page()
            phone.set_default_timeout(8000)
            phone.goto(origin)
            def back(expected=True):
                consumed=phone.evaluate(back_script)
                assert consumed == expected
            nav=phone.get_by_role("navigation", name="工作台导航")
            more=nav.get_by_role("button",name="更多",exact=True)
            expect(more).to_be_visible()
            back(False)
            phone.get_by_role("button",name="快捷操作",exact=True).click()
            back()
            expect(phone.locator(".quickList")).to_have_count(0)
            more.click()
            sheet=phone.locator("#workspaceMore")
            expect(sheet.get_by_role("link",name="切换站点")).to_have_attribute("href","/_agenthub/switch")
            expect(sheet.get_by_role("link",name="检查更新")).to_have_attribute("href","/_agenthub/update")
            back()
            expect(sheet).not_to_be_visible()
            more.click()
            sheet.get_by_role("button",name="设置",exact=True).click()
            expect(phone.locator(".side").get_by_role("link",name="检查更新")).to_be_visible()
            phone.get_by_role("button",name="隐私设置").click()
            expect(phone.locator(".preferencesPanel")).to_be_visible()
            back()
            expect(phone.get_by_role("button",name="隐私设置")).to_be_visible()
            back()
            phone.locator(".chatItem .entry").filter(has_text="Muse").click()
            phone.get_by_role("button",name="搜索聊天记录").click()
            back()
            expect(phone.locator(".historySearch")).to_have_count(0)
            back()
            phone.locator(".chatItem .entry").filter(has_text="分页测试群").click()
            phone.get_by_role("button",name="群成员",exact=True).click()
            expect(phone.locator("main header h3")).to_have_text("群成员")
            back()
            expect(phone.locator("main header h3")).to_have_text("分页测试群")
            back()
            expect(more).to_be_visible()
            back(False)
            android.close()
            print("PASS Android navigation, native actions and root fallback")
            browser.close()
            print("PASS downloads, 20/40/45, anchor, search, header widths, switching threads")
    finally:
        server.should_exit=True
        thread.join(timeout=8)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        run(Path(directory))
