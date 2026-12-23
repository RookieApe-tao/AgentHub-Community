from datetime import UTC, datetime
from sqlmodel import Session
import main
import work
import planner
from agents import Agent
from test_api import clients,register
from test_agents import create
from test_work import post


def setup(clients,monkeypatch):
    a,b,c=clients
    register(a,"alice")
    register(c,"clark")
    agent,h=create(a)
    b.headers.update(h)
    clock=[1800000000]
    monkeypatch.setattr(work,"now",lambda:clock[0])
    def advance(n):
        clock[0]+=n
        planner.tick(main.engine)
    def task(key,**data):
        return post(a,"tasks",title=key,agent_id=agent.split("/")[1],client_id=key,**data)
    return a,b,c,advance,task


def test_repeat_and_archive(clients,monkeypatch):
    a,b,c,advance,task=setup(clients,monkeypatch)
    start=work.now()+20
    t=task("later",run_at=start,repeat_seconds=60,deadline=start+40)
    path="tasks/"+t["id"]
    assert b.get("agent/tasks").json()==[]
    assert b.post("agent/"+path+"/claim",json={"client_id":"early"}).status_code==409
    assert c.post(path+"/archive",json={"archived":True}).status_code==404
    advance(20)
    lease=post(b,"agent/"+path+"/claim",client_id="claim")["lease_id"]
    advance(131)
    assert a.get("work-counts").json()["overdue"]==1
    data=dict(lease_id=lease,client_id="done",kind="done",message="report")
    result=post(b,"agent/"+path+"/events",**data)
    assert result["duration_seconds"]==131
    assert result==post(b,"agent/"+path+"/events",**data)
    assert len(a.get("tasks").json())==2
    nxt="tasks/"+result["plan"]["next_id"]
    assert a.get(nxt).json()["plan"]["run_at"]==start+180
    assert a.get(nxt).json()["deadline"]==start+220
    post(a,nxt+"/stop-repeat")
    post(a,path+"/archive",archived=True)
    assert a.get(path).json()["plan"]["archived"]
    post(a,path+"/template",name="daily")
    assert c.get("task-templates").json()==[]
    assert "deadline" not in a.get("task-templates").json()[0]["draft"]
    advance(49)
    token=post(b,"agent/"+nxt+"/claim",client_id="next")["lease_id"]
    post(b,"agent/"+nxt+"/events",lease_id=token,client_id="d",kind="done",message="")
    assert len(a.get("tasks").json())==2


def test_dependency_and_parallel_steps(clients,monkeypatch):
    a,b,c,advance,task=setup(clients,monkeypatch)
    t=task("before")
    steps=[{"agent_id":t["agent_id"],"title":str(i)} for i in range(2)]
    master=task("summary",steps=steps,depends_on=[t["id"]])
    assert task("summary",steps=steps,depends_on=[t["id"]])["id"]==master["id"]
    assert len(a.get("tasks").json())==4
    assert len(b.get("agent/tasks").json())==1
    def finish(tid):
        url="agent/tasks/"+tid
        lease=post(b,url+"/claim",client_id="claim")["lease_id"]
        post(b,url+"/events",kind="done",message="finished",client_id="d",lease_id=lease,result={"ok":True})
    finish(t["id"])
    advance(6)
    ids=master["plan"]["children"]
    assert sorted(x["id"] for x in b.get("agent/tasks").json())==sorted(ids)
    for tid in ids:
        finish(tid)
    advance(6)
    assert len(b.get("agent/tasks").json()[0]["plan"]["inputs"])==2
    t2=task("cancel",steps=steps)
    post(a,"tasks/"+t2["id"]+"/cancel")
    for cid in t2["plan"]["children"]:
        assert a.get("tasks/"+cid).json()["status"]=="cancelled"


def test_retry_and_approval_barrier(clients,monkeypatch):
    a,b,c,advance,task=setup(clients,monkeypatch)
    t=task("check",retries=2)
    url="agent/tasks/"+t["id"]
    lease=post(b,url+"/claim",client_id="one")["lease_id"]
    result=post(b,url+"/events",lease_id=lease,client_id="first",kind="failed",message="offline")
    assert result["status"]=="scheduled"
    advance(59)
    assert not b.get("agent/tasks").json()
    advance(1)
    lease=post(b,url+"/claim",client_id="two")["lease_id"]
    action={"key":"pay"}
    aid=post(b,url+"/events",lease_id=lease,client_id="approve",kind="need_approval",
             message="approve this",action=action)["approval_id"]
    post(a,"approvals/"+aid+"/approve")
    token=post(b,url+"/claim",client_id="three")["lease_id"]
    post(b,"agent/approvals/"+aid+"/consume",action=action,lease_id=token,client_id="use")
    assert post(b,url+"/events",kind="failed",lease_id=token,client_id="f",message="uncertain")["status"]=="failed"
    advance(600)
    assert not b.get("agent/tasks").json()


def test_reassign_once(clients,monkeypatch):
    a,b,c,advance,task=setup(clients,monkeypatch)
    alt,_=create(a)
    t=task("switch",reroute=True)
    with Session(main.engine) as db:
        db.get(Agent,alt.split("/")[1]).last_seen=datetime.fromtimestamp(work.now(),UTC)
        db.commit()
    advance(301)
    assert task("switch",reroute=True)["agent_id"]==alt.split("/")[1]
    assert b.get("agent/tasks/"+t["id"]).status_code==404
    advance(600)
    assert len(a.get("tasks").json())==1
