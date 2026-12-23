"""QA-only Chrome form and PostgreSQL workflow test."""
from contextlib import ExitStack
from playwright.sync_api import expect,sync_playwright
from admin_agents_api import qa_origin
from browser_smoke import button,assert_width
from collaboration_api import Fixture,key,event
from task_planner import wait_for


def run():
    with ExitStack() as stack,sync_playwright() as pw:
        site=qa_origin()
        f=Fixture(stack,site)
        reviewer,rid=f.agent(f.a,"审阅")
        editor,eid=f.agent(f.a,"汇总")
        browser=pw.chromium.launch(channel="chrome")
        errors=[]
        for width in (320,1360):
            page=browser.new_page(viewport={"width":width,"height":850})
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.context.add_cookies([dict(name=k,value=v,url=site) for k,v in f.a.cookies.items()])
            page.goto(site,wait_until="networkidle")
            if page.locator("dialog.noticePanel[open]").count():
                button(page,"我知道了")
            button(page,"任务")
            button(page,"新建任务")
            page.get_by_label("协作模式").select_option("review")
            page.get_by_label("协作目标").fill("评审流程测试")
            page.get_by_label("评审标准").fill("核对事实")
            page.get_by_label("汇总助手").select_option(eid)
            page.locator(".workform fieldset select").nth(0).select_option(f.xid)
            page.locator(".workform fieldset select").nth(1).select_option(rid)
            assert_width(page)
            with page.expect_response(lambda r:r.url.endswith("/api/v1/tasks") and r.request.method=="POST") as resp:
                button(page,"确认分工并派发")
            assert resp.value.ok,resp.value.text()
            root=resp.value.json()
            expect(page.locator(".planInfo")).to_contain_text("修订")
            assert_width(page)
            if width==320:
                f.a.write("/tasks/"+root["id"]+"/cancel")
            else:
                for i,(bot,tid) in enumerate(zip([f.x,reviewer,f.x,editor],root["plan"]["children"]+[root["id"]])):
                    wait_for(lambda:f.a.read("/tasks/"+tid)["status"]=="pending")
                    f.b.read("/tasks/"+tid,{404})
                    lease=bot.write("/agent/tasks/"+tid+"/claim",client_id=key())
                    assert len(lease["plan"].get("inputs",[]))==i
                    event(bot,tid,lease["lease_id"],"done",result={"stage":i})
                expect(page.locator(".workmain .workstatus")).to_have_text("已完成",timeout=12000)
            page.close()
            assert not errors,errors
            print("PASS review workflow",width,flush=True)
        browser.close()
        upload=f.a.write("/conversations/agent/"+f.xid+"/files",name="sample.txt",client_id=key(),content="YWJj")
        src=f.a.write("/tasks",agent_id=f.xid,title="资料",client_id=key())
        dest=f.a.write("/tasks",agent_id=rid,title="定向交接",client_id=key(),depends_on=[src["id"]],
            collaboration={"mode":"handoff","fields":["message"],"files":[upload["id"]]})
        lease=f.x.write("/agent/tasks/"+src["id"]+"/claim",client_id=key())
        event(f.x,src["id"],lease["lease_id"],"done",result={"private":True})
        wait_for(lambda:f.a.read("/tasks/"+dest["id"])["status"]=="pending")
        path="/agent/tasks/"+dest["id"]
        lease=reviewer.write(path+"/claim",client_id=key())
        assert "result" not in lease["plan"]["inputs"][0]
        payload={"client_id":key(),"lease_id":lease["lease_id"]}
        url=path+"/files/"+upload["id"]
        assert reviewer.post(url,json=payload).content==b"abc"
        f.a.write("/personal/files/"+upload["id"]+"/delete")
        assert reviewer.post(url,json=payload).status_code==404
        event(reviewer,dest["id"],lease["lease_id"],"done")
        print("PASS field whitelist and lease-bound file access",flush=True)


if __name__=="__main__":
    run()
