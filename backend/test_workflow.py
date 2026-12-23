"""Exercise the same lease/approval surface as a remote short-poll assistant."""
import main
import planner
import work
from test_api import clients,register
from test_work import post
from test_messaging import upload


def setup(clients,monkeypatch):
    owner,bot,other=clients
    register(owner,"alice")
    register(other,"bob")
    secrets=[post(owner,"agents",name=s) for s in ("作者","审阅","编辑")]
    ids=[s["agent"]["id"] for s in secrets]
    clock=[work.now()]
    monkeypatch.setattr(work,"now",lambda:clock[0])

    def claim(index,tid):
        bot.headers["Authorization"]="Bearer "+secrets[index]["token"]
        url="agent/tasks/"+tid
        return post(bot,url+"/claim",client_id="claim")

    def finish(index,tid,**result):
        lease=claim(index,tid)
        data=dict(client_id="complete",lease_id=lease["lease_id"],kind="done",message=str(index),result=result)
        url="agent/tasks/"+tid+"/events"
        assert post(bot,url,**data)==post(bot,url,**data)
        clock[0]+=6
        planner.tick(main.engine)
        return lease["plan"].get("inputs",[])
    return owner,bot,other,ids,claim,finish


def test_review(clients,monkeypatch):
    owner,bot,other,(a,b,c),claim,finish=setup(clients,monkeypatch)
    data=dict(agent_id=c,title="编辑",client_id="review",
              steps=[dict(title="写作",agent_id=i) for i in [a,b,a]],
              collaboration=dict(mode="review",criteria="核实来源",roles=["作者","审阅","修订"]))
    master=post(owner,"tasks",**data)
    assert post(owner,"tasks",**data)==master
    first,second,third=master["plan"]["children"]
    assert other.get("tasks/"+second).status_code==404
    finish(0,first,draft="初稿")
    assert bot.get("agent/tasks/"+second).status_code==404
    assert finish(1,second,changes="退回修订")[0]["result"]["draft"]=="初稿"
    assert finish(0,third,final="终稿")[1]["result"]["changes"]=="退回修订"
    assert len(finish(2,master["id"]))==3
    data["collaboration"]["mode"]="relay"
    data["client_id"]="relay"
    parent=post(owner,"tasks",**data)
    first,second,third=parent["plan"]["children"]
    finish(0,first)
    claim(1,second)
    post(owner,"tasks/"+parent["id"]+"/cancel")
    assert "inputs" not in bot.get("agent/tasks/"+second).json()["plan"]
    assert owner.get("tasks/"+third).json()["status"]=="cancelled"


def test_handoff(clients,monkeypatch):
    owner,bot,other,(a,b,c),claim,finish=setup(clients,monkeypatch)
    file=post(owner,"conversations/agent/"+a+"/files",**upload())["id"]
    src=post(owner,"tasks",agent_id=a,title="source",client_id="source")
    data=dict(agent_id=b,title="dest",client_id="dest",depends_on=[src["id"]],
              collaboration=dict(mode="handoff",fields=["message"],files=[file]))
    assert owner.post("tasks",json={**data,"reroute":True}).status_code==422
    dest=post(owner,"tasks",**data)
    finish(0,src["id"],private="secret")
    lease=claim(1,dest["id"])
    assert "result" not in lease["plan"]["inputs"][0]
    body={"lease_id":lease["lease_id"],"client_id":"file"}
    path="agent/tasks/"+dest["id"]+"/files/"
    assert bot.post(path+file,json=body).content==b"abc"
    assert bot.post(path+"another",json=body).status_code==403
    post(owner,"personal/files/"+file+"/delete")
    assert bot.post(path+file,json=body).status_code==404
    post(owner,"tasks/"+dest["id"]+"/cancel")
    assert bot.post(path+file,json=body).status_code==409


def test_proposal(clients,monkeypatch):
    owner,bot,other,(a,b,c),claim,finish=setup(clients,monkeypatch)
    proposal=post(owner,"tasks",title="规划",agent_id=a,client_id="proposal",collaboration=dict(mode="proposal"))
    pid=proposal["id"]
    finish(0,pid,steps=[dict(title="建议",agent_name="作者")])
    assert len(owner.get("tasks").json())==1
    data=dict(title="执行",agent_id=b,client_id="execute",steps=[dict(title="手动编辑",agent_id=c)],
              collaboration=dict(mode="command",proposal_id=pid,roles=["编辑"]))
    assert post(owner,"tasks",**data)==post(owner,"tasks",**data)
    data["client_id"]="again"
    assert owner.post("tasks",json=data).status_code==409
    post(owner,"agents/"+a+"/card",name="作者",platform="",capabilities="编程、写作",poll_seconds=0)
    rank=owner.get("task-routing?capability=编程").json()
    assert [r["id"] for r in rank if r["eligible"]]==[a]
    assert other.get("task-routing").json()==[]
    r=post(owner,"tasks",title="编程",agent_id="auto",client_id="auto",collaboration=dict(mode="route",capability="编程"))
    assert r["agent_id"]==a


def test_compare(clients,monkeypatch):
    owner,bot,other,(a,b,c),claim,finish=setup(clients,monkeypatch)
    t=post(owner,"tasks",title="同题",body="独立回答",agent_id=c,client_id="cmp",
           steps=[dict(title="a",agent_id=a),dict(title="b",agent_id=b)],
           collaboration=dict(mode="compare",roles=["甲","乙"]))
    first,second=t["plan"]["children"]
    finish(0,first,answer="私有")
    lease=claim(1,second)
    assert lease["body"]=="独立回答" and "inputs" not in lease["plan"]
    assert bot.get("agent/tasks/"+first).status_code==404
    post(owner,"agents/"+b+"/revoke")
    assert bot.get("agent/tasks/"+second).status_code==401
