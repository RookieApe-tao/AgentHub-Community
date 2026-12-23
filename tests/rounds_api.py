"""Generation policy and private lookup with real QA roles, never production."""
from contextlib import ExitStack
from admin_agents_api import admin_origin,operator,qa_origin
from collaboration_api import Fixture,Client,key


def run():
    root,console=qa_origin(),admin_origin()
    with ExitStack() as stack:
        f=Fixture(stack,root)
        ops=stack.enter_context(Client(base_url=console+"/api/v1",headers={"Origin":console},trust_env=False))
        ops.write("/login",**operator())
        path="/admin/ops-policy"
        old=ops.read(path)
        ops.write(path,{422},**dict(old,ai_turns=21))
        changed=ops.write(path,**dict(old,ai_turns=(old["ai_turns"]+1)%21))
        try:
            assert changed["ai_turns"]!=old["ai_turns"]
            ops.write(path,{409},**old)
        finally:
            ops.write(path,**dict(old,version=changed["version"]))
        print("PASS generation policy range, update, stale write and restore")
        private="/agents/"+f.xid
        tid=f.a.write(private+"/threads",name="测试")["id"]
        m=f.a.write(private+"/messages",thread_id=tid,body="私密记录",client_id=key())
        assert f.a.write("/history-search",query="私密记录")[0]["id"]==m["id"]
        assert not f.b.write("/history-search",query="私密记录")
        item=f.a.write("/library",kind="knowledge",title="私人",body="私密文字",agents=[f.xid])
        assert f.x.read("/agent/library?q=私密")[0]["id"]==item["id"]
        assert not f.y.read("/agent/library?q=私密")
        f.a.write("/library/"+item["id"]+"/save",**dict(item,agents=[]))
        assert not f.x.read("/agent/library?q=私密")
        f.a.write("/library/"+item["id"]+"/delete")
        print("PASS private history, knowledge grants, revocation and deletion")


if __name__=="__main__":
    run()
