"""Live PostgreSQL QA only. Tests real background releases, restarts and simultaneous ticks."""
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
import subprocess
import time

from playwright.sync_api import expect,sync_playwright

from admin_agents_api import admin_origin,operator,qa_origin
from browser_smoke import button,assert_width
from collaboration_api import Client,Fixture,key,event


def wait_for(test):
    for _ in range(40):
        value=test()
        if value:
            return value
        time.sleep(.5)
    raise AssertionError("scheduled transition timed out")


def run():
    with ExitStack() as stack:
        site,console=qa_origin(),admin_origin()
        admin=stack.enter_context(Client(base_url=console+"/api/v1",headers={"Origin":console},trust_env=False))
        admin.write("/login",**operator())
        f=Fixture(stack,site)
        user=f.a
        spare,sid=f.agent(user,"执行助手")
        spare.read("/agent/profile")
        policy="/admin/ops-policy"
        old=admin.read(policy)

        def create(**fields):
            return user.write("/tasks",**dict(dict(title=key(),client_id=key(),agent_id=f.xid),**fields))

        def claim(bot,t):
            return bot.write("/agent/tasks/"+t+"/claim",client_id=key())["lease_id"]

        def read(t):
            return user.read("/tasks/"+t)

        try:
            admin.write(policy,**{**old,"retry_seconds":2,"offline_seconds":2})
            switched=create(reroute=True)["id"]
            wait_for(lambda:read(switched)["agent_id"]==sid)
            f.x.read("/agent/tasks/"+switched,{404})
            lease=claim(spare,switched)
            event(spare,switched,lease,"done")
            clock=int(time.time())
            scheduled=create(title="周期巡检",run_at=clock+8,deadline=clock+10,repeat_seconds=600,retries=1)
            t=scheduled["id"]
            f.x.write("/agent/tasks/"+t+"/claim",{409},client_id=key())
            assert not f.x.read("/agent/tasks")
            f.b.read("/tasks/"+t,{404})
            def worker(_):
                subprocess.run(["docker","exec","agenthubqa-backend-1","python","-c",
                                "import main,planner;planner.tick(main.engine)"],check=True)
            time.sleep(max(0,clock+8-time.time()))
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(worker,range(2)))
            wait_for(lambda:read(t)["status"]=="pending")
            assert sum(e["kind"]=="released" for e in read(t)["history"])==1
            wait_for(lambda:any(e["kind"]=="overdue" for e in read(t)["history"]))
            args=dict(lease_id=claim(f.x,t),kind="done",message="ok",client_id=key(),result={"cost":42})
            done=f.x.write("/agent/tasks/"+t+"/events",**args)
            again=f.x.write("/agent/tasks/"+t+"/events",**args)
            assert again["plan"]["next_id"]==done["plan"]["next_id"]
            assert len(user.read("/tasks"))==3
            user.write("/tasks/"+done["plan"]["next_id"]+"/cancel")
            user.write("/tasks/"+t+"/archive",archived=True)
            user.write("/tasks/"+t+"/template",name="巡检模板")
            assert not f.b.read("/task-templates")
            print("PASS offline reroute, early rejection, overlapping scheduler ticks, deadline and repeat replay",flush=True)
            base=create(retries=1)["id"]
            master=create(title="汇总协作",depends_on=[base],steps=[
                dict(title="库存",agent_id=sid),dict(title="价格",agent_id=f.xid)])
            children=master["plan"]["children"]
            assert not spare.read("/agent/tasks")
            assert event(f.x,base,claim(f.x,base),"failed")["status"]=="scheduled"
            wait_for(lambda:read(base)["status"]=="pending")
            event(f.x,base,claim(f.x,base),"done")
            wait_for(lambda:all(read(k)["status"]=="pending" for k in children))
            for bot,cid in zip((spare,f.x),children):
                event(bot,cid,claim(bot,cid),"done",result={"value":cid})
            wait_for(lambda:read(master["id"])["status"]=="pending")
            summary=f.x.read("/agent/tasks/"+master["id"])
            assert {item["result"]["value"] for item in summary["plan"]["inputs"]}==set(children)
            spare.read("/agent/tasks/"+master["id"],{404})
            event(f.x,master["id"],claim(f.x,master["id"]),"done")
            print("PASS private dependencies, delayed retry, parallel work and restricted result delivery",flush=True)
        finally:
            admin.write(policy,**{**old,"version":admin.read(policy)["version"]})
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="chrome")
            for width in (390,1360):
                tab=browser.new_page(viewport={"width":width,"height":844})
                errors=[]
                tab.on("pageerror",lambda e:errors.append(str(e)))
                tab.set_default_timeout(12000)
                tab.context.add_cookies([dict(name=k,value=v,url=site) for k,v in user.cookies.items()])
                tab.goto(site,wait_until="networkidle")
                if tab.locator("dialog.noticePanel[open]").count():
                    button(tab,"我知道了")
                button(tab,"任务")
                button(tab,"看板")
                expect(tab.locator(".laneGrid")).to_be_visible()
                assert_width(tab)
                if width==390:
                    button(tab,"返回")
                button(tab,"日历")
                expect(tab.locator(".dayGrid button")).to_have_count(42)
                assert_width(tab)
                if width==390:
                    button(tab,"返回")
                button(tab,"结果归档")
                tab.locator(".workside .entry").filter(has_text="周期巡检").first.click()
                expect(tab.locator(".timeline")).to_contain_text("42")
                if width==390:
                    button(tab,"返回")
                button(tab,"新建任务")
                tab.get_by_label("任务模板").select_option(label="巡检模板")
                expect(tab.get_by_label("任务标题")).to_have_value("周期巡检")
                tab.get_by_label("重复间隔（分钟）").fill("0")
                tab.get_by_text("前置依赖与多助手协作",exact=True).click()
                button(tab,"添加子任务")
                tab.get_by_label("子任务名称 1").fill("测试子任务")
                tab.get_by_label("执行助手 1").select_option(sid)
                assert_width(tab)
                with tab.expect_response(lambda r:r.url.endswith("/api/v1/tasks") and r.request.method=="POST") as res:
                    button(tab,"确认派发")
                assert res.value.ok,res.value.status
                expect(tab.locator(".planLinks")).to_contain_text("测试子任务")
                assert_width(tab)
                assert not errors,errors
                tab.close()
                print("PASS board, calendar, archive, template and collaboration form",width,flush=True)
            browser.close()


if __name__=="__main__":
    run()
