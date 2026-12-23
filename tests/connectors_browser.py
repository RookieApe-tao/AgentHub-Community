"""Account-scoped connector and linked poll-reply checks. Disposable QA only."""
from contextlib import ExitStack

from playwright.sync_api import sync_playwright, expect

from admin_agents_api import qa_origin
from browser_smoke import assert_width
from collaboration_api import Fixture


def run():
    root = qa_origin()
    with ExitStack() as stack, sync_playwright() as driver:
        f = Fixture(stack, root)
        second, second_id = f.agent(f.a, "助手丙")
        path = "/connectors/" + f.xid
        f.b.read(path, {404})
        f.b.write(path, {404}, mode="local")
        f.x.read(path, {401})
        browser = driver.chromium.launch()
        page = browser.new_page(viewport={"width":390, "height":800})
        page.set_default_timeout(12000)
        assert page.request.post(root+"/api/v1/login", data={
            "id":f.alice["id"], "password":f.alice["password"]}).ok
        page.goto(root)
        page.get_by_role("navigation", name="工作台导航").get_by_role("button",name="助手",exact=True).click()
        page.get_by_role("button",name="接入与对比",exact=True).click()
        hub = page.locator(".connectHub")
        expect(hub).to_be_visible()
        if hub.locator(":scope > summary").count():
            hub.locator(":scope > summary").click()
        hub.get_by_label("配置助手").select_option(f.xid)
        hub.get_by_label("接入方式").select_option("local")
        hub.get_by_label("角色指令").fill("校对文本")
        hub.get_by_role("button",name="保存接入配置").click()
        expect(hub).to_contain_text("配置已保存")
        assert f.a.read(path)["role"] == "校对文本"
        for name in ("助手甲","助手丙"):
            hub.get_by_role("checkbox", name=name).check()
        hub.get_by_role("button",name="批量暂停").click()
        expect(hub).to_contain_text("已暂停")
        hub.get_by_role("button",name="批量恢复").click()
        expect(hub).to_contain_text("已恢复")
        hub.get_by_placeholder("分别发送同一问题").fill("请独立作答")
        hub.get_by_role("button",name="提问并对比").click()
        expect(hub.get_by_text("等待领取", exact=False)).to_have_count(2)
        for agent, answer, aid in ((f.x,"甲回答", f.xid),(second,"丙回答", second_id)):
            inbox = agent.read("/agent/inbox")["items"]
            assert [m["body"] for m in inbox] == ["请独立作答"]
            mid = inbox[0]["id"]
            agent.write("/agent/inbox/ack",event_ids=[mid])
            agent.write("/agent/messages",client_id=f"answer.{mid}",body=answer)
            f.b.read(f"/connectors/{aid}/latest?prompt={mid}", {404})
            assert f.a.read(f"/connectors/{aid}/latest")["text"] == answer
            expect(hub).to_contain_text(answer, timeout=10000)
        for width in (320,390,768,920,1360):
            print("checking", width, flush=True)
            page.set_viewport_size({"width":width,"height":850})
            assert_width(page)
        print('verified; closing', flush=True)
        browser.close()
        print("PASS scoped connector settings, batch, linked replies and five widths")


if __name__ == "__main__":
    run()
