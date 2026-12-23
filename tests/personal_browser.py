"""Run only on the disposable user and admin services."""
from admin_agents_api import qa_origin, admin_origin, operator
from api_smoke import credentials
from browser_smoke import button, assert_width
from playwright.sync_api import sync_playwright, expect


def run():
    base = qa_origin()
    admin = admin_origin()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        a, b = [browser.new_page(viewport={"width": w, "height": 850}) for w in (1340,390)]
        alice, bob = credentials(), credentials()
        def post(page, path, data, origin=base):
            response = page.request.post(origin+"/api/v1/"+path, data=data)
            assert response.ok, (path, response.status)
            return response.json()
        for p, user in ((a,alice),(b,bob)):
            post(p,"register",user)
            post(p,"login",dict(id=user["id"],password=user["password"]))
        post(a,"friends/"+bob["id"],{"action":"request"})
        post(b,"friends/"+alice["id"],{"action":"accept"})
        post(a,"conversations/friend/"+bob["id"]+"/files",dict(client_id="test",name="note.txt",content="YWJj"))
        for p in (a,b):
            p.goto(base)
            button(p,"设置")
            button(p,"我的文件")
            expect(p.get_by_text("note.txt" if p==a else "暂无附件",exact=True)).to_be_visible()
            assert_width(p)
        a.on("dialog",lambda dialog:dialog.accept())
        button(a,"删除")
        expect(a.get_by_text("暂无附件")).to_be_visible()
        button(a,"登录会话")
        expect(a.get_by_text("登录成功",exact=True)).to_be_visible()
        button(a,"个人资料")
        a.get_by_label("个性签名").fill("工作中")
        button(a,"保存资料")
        expect(a.get_by_text("已保存",exact=True)).to_be_visible()
        button(a,"关于与反馈")
        a.get_by_label("反馈内容").fill("自动验收意见反馈")
        button(a,"提交反馈")
        expect(a.get_by_text("反馈已提交")).to_be_visible()
        op=browser.new_page()
        post(op,"login",operator(),admin)
        rows=op.request.get(admin+"/api/v1/admin/reports").json()["items"]
        rid=next(r["id"] for r in rows if r["author"]=="user:"+alice["id"] and r["kind"]=="feedback")
        post(op,f"admin/reports/{rid}/decision",dict(decision="reply",reason="验收反馈已收到"),admin)
        assert any("验收反馈已收到"==r["body"] for r in a.request.get(base+"/api/v1/notifications").json())
        post(a,"personal/close",dict(id=alice["id"],password=alice["password"]))
        assert a.request.get(base+"/api/v1/me").status==401
        browser.close()
        print("PASS settings, files, login history, signature, operator reply and closure")


if __name__ == "__main__":
    run()
