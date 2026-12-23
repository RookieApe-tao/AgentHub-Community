"""QA pair only. Verify membership boundaries, media, receipts and contact controls."""
from contextlib import ExitStack
from base64 import b64encode

from playwright.sync_api import expect,sync_playwright

from admin_agents_api import qa_origin
from browser_smoke import assert_width,button
from collaboration_api import Fixture,key


def run():
    with ExitStack() as stack:
        site=qa_origin()
        f=Fixture(stack,site)
        a,b,c=f.a,f.b,f.c
        aid,bid=f.alice["id"],f.bob["id"]
        prefs="/contacts/"+bid
        portrait="/portraits/user/"+aid
        room=a.write("/groups",name="协作群",user_ids=[bid],agent_ids=[f.xid])
        gid=room["id"]
        path="/groups/"+gid
        icon="/portraits/group/"+gid
        image=dict(rgba=b64encode(bytes([14,120,60,255])*96*96).decode())
        a.write(portrait,**image)
        a.write(icon,**image)
        a.write("/portraits/agent/"+f.xid,**image)
        assert b.get(portrait).headers["content-type"]=="image/png"
        assert not c.read("/portraits")
        assert c.get(portrait).status_code==404
        assert b.get(icon).status_code==404
        a.write(path+"/transfer",{409},user_id=bid)
        b.write(path+"/accept")
        assert len(b.read("/portraits"))==3
        b.write(icon,{403},**image)
        b.write(path+"/bulletin",{403},body="blocked")
        b.write(path+"/remove",{403},user_id=aid)
        a.write(path+"/bulletin",body="项目进度")
        gm=b.read(path)["messages"][0]
        assert b.read(path)["bulletin"]=="项目进度"
        state="/conversations/group/"+gid
        b.write(state,read_id=gm["id"])
        assert a.read(state+"/receipts")["readers"]==[dict(since=0,read=gm["id"])]
        c.read(state+"/receipts",{403,404})
        a.write(path+"/remove",user_id=bid)
        b.read(path,{403,404})
        assert b.get(icon).status_code==404
        a.write(path+"/members",user_ids=[bid])
        b.write(path+"/accept")
        assert not b.read(path)["messages"]
        print("PASS portrait scope, bulletin, group read position, removal and restricted rejoin",flush=True)
        url="/conversations/friend/"+bid
        fid=a.write(url+"/files",name="image.png",content=b64encode(a.get(portrait).content).decode(),client_id=key())
        b.write("/conversations/friend/"+aid,read_id=fid["message_id"])
        assert a.read(url+"/receipts")["readers"][0]["read"]==fid["message_id"]
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel="chrome")
            tab=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            errors=[]
            tab.on("pageerror",lambda exc:errors.append(str(exc)))
            tab.set_default_timeout(15000)
            tab.context.add_cookies([dict(name=k,value=v,url=site) for k,v in a.cookies.items()])
            tab.goto(site,wait_until="domcontentloaded")
            notice=tab.locator("dialog.noticePanel[open]")
            tab.wait_for_timeout(800)
            if notice.count():
                button(tab,"我知道了")
            tab.locator(".chatItem .entry").filter(has_text=f.bob["name"]).click()
            expect(tab.locator(".readStamp")).to_contain_text("已读")
            button(tab,"预览图片")
            expect(tab.locator(".pictureViewer img")).to_be_visible()
            assert tab.locator(".pictureViewer img").evaluate("el=>el.naturalWidth")==96
            button(tab,"关闭")
            button(tab,"表情和快捷回复")
            button(tab,"👍")
            button(tab,"表情和快捷回复")
            tab.get_by_placeholder("新建快捷回复").fill("一起讨论")
            button(tab,"添加")
            button(tab,"一起讨论")
            expect(tab.get_by_placeholder("输入消息…")).to_have_value("👍一起讨论")
            button(tab,"发送")
            expect(tab.get_by_text("👍一起讨论",exact=True)).to_be_visible()
            assert_width(tab)
            button(tab,"返回")
            button(tab,"通讯录")
            tab.locator(".side .entry").filter(has_text=f.bob["name"]).click()
            tab.get_by_label("好友备注").fill("私密备注")
            button(tab,"保存备注")
            expect(tab.get_by_text("备注已保存")).to_be_visible()
            assert not b.read("/contacts")
            tab.on("dialog",lambda dialog:dialog.accept())
            button(tab,"加入黑名单")
            expect(tab.get_by_role("heading",name="好友申请")).to_be_visible()
            b.write("/friends/"+aid,{403},action="request")
            b.read("/messages/"+aid,{403})
            b.write("/contacts/"+aid,action="unblock")
            b.write("/friends/"+aid,{403},action="request")
            button(tab,"返回")
            button(tab,"设置")
            button(tab,"隐私设置")
            button(tab,"移出黑名单")
            expect(tab.get_by_text("黑名单 · 0")).to_be_visible()
            assert_width(tab)
            button(tab,"返回")
            button(tab,"个人资料")
            tab.locator(".pictureEdit input").set_input_files(dict(
                name="avatar.png",mimeType="image/png",buffer=a.get(portrait).content))
            expect(tab.get_by_role("button",name="恢复默认头像")).to_be_visible()
            button(tab,"恢复默认头像")
            expect(tab.get_by_role("button",name="恢复默认头像")).to_have_count(0)
            button(tab,"返回")
            button(tab,"会话")
            tab.locator(".chatItem .entry").filter(has_text="协作群").click()
            button(tab,"群成员")
            tab.locator(".bulletinForm textarea").fill("本周例会")
            with tab.expect_response("**/bulletin") as update:
                button(tab,"更新公告")
            assert update.value.ok
            expect(tab.locator(".bulletinForm textarea")).to_have_value("本周例会")
            expect(tab.get_by_role("button",name="转让群主")).to_be_visible()
            assert_width(tab)
            button(tab,"返回")
            expect(tab.locator(".groupNews")).to_contain_text("本周例会")
            assert not errors,errors
            browser.close()
        print("PASS mobile image preview, receipts, emoji, custom draft, private remark, block and unblock",flush=True)
        b.write("/friends/"+aid,action="request")
        a.write("/friends/"+bid,action="accept")
        a.write(prefs,action="remove")
        a.write(path+"/transfer",user_id=bid)
        a.write(path+"/dissolve",{403},confirm_name="协作群")
        b.write(icon,rgba="")
        b.write(path+"/dissolve",{422},confirm_name="wrong")
        b.write(path+"/dissolve",confirm_name="协作群")
        assert not a.read("/groups") and not b.read("/groups")
        a.read(path,{403,404})
        print("PASS delete friend, transfer ownership, dissolve group and revoke visibility")


if __name__=="__main__":
    run()
