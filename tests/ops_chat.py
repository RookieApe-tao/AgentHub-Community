"""Disposable PostgreSQL pair only. Includes real dump and temporary database restoration."""
from contextlib import ExitStack
import subprocess
from playwright.sync_api import expect, sync_playwright

from admin_agents_api import admin_origin, operator, qa_origin
from browser_smoke import assert_width, button
from collaboration_api import Client, Fixture, key


def worker():
    subprocess.run(["docker","exec","-e","AGENTHUB_DRILL_QA=1","-w","/tmp/qa",
                    "agenthubqa-db-1","sh","deploy/jobs.sh"],check=True)


def run():
    with ExitStack() as stack:
        site,console=qa_origin(),admin_origin()
        admin=stack.enter_context(Client(base_url=console+"/api/v1",headers={"Origin":console},trust_env=False,timeout=20))
        admin.read("/admin/ops-policy",{401})
        admin.write("/login",**operator())
        f=Fixture(stack,site)
        assert admin.read("/admin/login-events?result=success&q="+f.alice["id"])[0]["account_id"]==f.alice["id"]
        assert not admin.read("/admin/login-events?result=failure&q="+f.alice["id"])
        url="/conversations/friend/"+f.bob["id"]
        other="/conversations/friend/"+f.alice["id"]
        marker=key()
        msg=f.a.write("/messages/"+f.bob["id"],client_id=key(),body=marker)
        payload=dict(message_id=msg["id"])
        f.b.write(other+"/recall",{403},**payload)
        f.c.write(other+"/forward",{403},kind="friend",peer=f.bob["id"],client_id=key(),**payload)
        req=dict(kind="agent",peer=f.xid,client_id=key(),**payload)
        assert f.a.write(url+"/forward",**req)==f.a.write(url+"/forward",**req)
        gid=f.a.write("/groups",name="QA",user_ids=[f.bob["id"]],agent_ids=[])["id"]
        f.b.write("/groups/"+gid+"/accept")
        f.a.write(url+"/forward",kind="group",peer=gid,client_id=key(),**payload)
        group="/conversations/group/"+gid
        gm=f.b.read("/groups/"+gid)["messages"][0]
        f.b.write(group,action="clear")
        assert not f.b.read("/groups/"+gid)["messages"]
        f.a.write(group+"/recall",message_id=gm["id"])
        print("PASS conversation isolation and forwarding",flush=True)
        policy="/admin/ops-policy"
        old=admin.read(policy)
        settings=admin.read("/admin/settings")
        try:
            admin.write(policy,**{**old,"upload_rate":1})
            admin.write(policy,{409},**old)
            file=dict(name="test.txt",client_id=key(),content="YWJj")
            fid=f.a.write(url+"/files",**file)["id"]
            f.a.write(url+"/files",{429},**{**file,"client_id":key()})
            found=admin.read("/admin/files?q="+fid)
            assert found["total"]==1 and "content" not in found["items"][0]
            admin.write("/admin/files/"+fid+"/purge",reason="QA removal")
            f.b.read("/files/"+fid,{404})
            csv=admin.get("/admin/paged/audit?action=storage&export=1")
            assert csv.is_success and b"storage" in csv.content and b"QA removal" not in csv.content
            admin.write("/admin/settings",**{**settings,"announcement":marker})
            item=admin.read("/admin/history")[0]
            assert item["body"]==marker and f.a.read("/announcement-history")[0]["body"]==marker
            admin.write("/admin/history/"+str(item["id"])+"/hide")
            assert marker not in str(f.b.read("/announcement-history"))
        finally:
            admin.write(policy,**{**old,"version":admin.read(policy)["version"]})
            admin.write("/admin/settings",**settings)
        print("PASS policy, purge, masked export, history",flush=True)
        for kind in ("backup","drill"):
            jid=admin.write("/admin/jobs/"+kind)["id"]
            admin.write("/admin/jobs/"+kind,{409})
            worker()
            item=next(j for j in admin.read("/admin/jobs") if j["id"]==jid)
            assert item["state"]=="done",item
            print("PASS",kind,item["summary"],flush=True)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel="chrome")
            errors=[]
            def page(origin,client,suffix=""):
                tab=browser.new_page(viewport={"width":390,"height":844})
                tab.set_default_timeout(10000)
                tab.on("pageerror",lambda exc:errors.append(str(exc)))
                tab.context.add_cookies([dict(name=k,value=v,url=origin) for k,v in client.cookies.items()])
                tab.goto(origin+suffix,wait_until="domcontentloaded")
                return tab

            panel=page(console,admin,"/#settings")
            for section,selector in (("settings","#keep_days"),("storage","#fileQuery"),("monitor",".opsLine"),
                                     ("audit","#auditQ"),("groups","#groupsQ")):
                panel.goto(console+"/#"+section)
                panel.locator(selector).first.wait_for()
                assert_width(panel)
            tab=page(site,f.a)
            def menu():
                button(tab,f.bob["name"]+" 会话操作")
            menu()
            button(tab,"置顶会话")
            expect(tab.get_by_text("置顶 · 1")).to_be_visible()
            menu()
            button(tab,"隐藏会话")
            button(tab,"已隐藏")
            menu()
            button(tab,"恢复会话")
            tab.locator(".chatItem .entry").filter(has_text=f.bob["name"]).click()
            tab.get_by_role("button",name="搜索聊天记录").click()
            tab.get_by_label("聊天记录关键词").fill(marker)
            expect(tab.locator(".bubbleText")).to_have_count(1)
            button(tab,"消息操作")
            button(tab,"引用回复")
            expect(tab.get_by_placeholder("输入消息…")).to_have_value("「"+f.alice["name"]+"」 "+marker+"\n")
            tab.locator(".bubbleText").first.get_by_label("消息操作").click()
            button(tab,"转发")
            tab.locator(".chatChoices button").filter(has_text="助手甲").click()
            expect(tab.get_by_text("已转发至 助手甲")).to_be_visible()
            tab.on("dialog",lambda dialog:dialog.accept())
            tab.locator(".bubbleText").first.get_by_label("消息操作").click()
            button(tab,"撤回消息")
            expect(tab.get_by_text("［消息已撤回］")).to_be_visible()
            assert_width(tab)
            assert not errors,errors
            browser.close()
        admin.write("/admin/groups/"+gid+"/warn",reason=marker)
        assert marker in f.a.read("/notifications")[0]["body"]
        f.a.write(url,action="clear")
        assert not f.a.read("/messages/"+f.bob["id"])
        assert f.b.read("/messages/"+f.alice["id"])
        print("PASS mobile controls, search, quote, forward, recall, group notice and private clear")


if __name__=="__main__":
    run()
