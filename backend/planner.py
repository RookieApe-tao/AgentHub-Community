"""Durable task scheduling. PostgreSQL row locks arbitrate delivery across workers."""
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Column, JSON, UniqueConstraint, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, select

import work as w
from agents import Agent, connection_status
from isolation import identify
from models import Account, PlatformSettings

END={"done","failed","cancelled"}


class TaskTemplate(SQLModel,table=True):
    __table_args__=(UniqueConstraint("owner","name"),)
    id: str=Field(primary_key=True,default_factory=w.uid)
    owner: str=Field(foreign_key="account.id",index=True)
    name: str
    draft: dict=Field(sa_column=Column(JSON,nullable=False))


class SaveTemplate(w.Strict):
    name: w.Key


class Archive(w.Strict):
    archived: bool


def policy(db):
    return db.execute(text("SELECT retry_seconds,offline_seconds FROM opspolicy WHERE id=1")).one()


def set_wake(t):
    p=t.plan
    times=[]
    if t.status not in END:
        if t.deadline and not p.get("reminded"):
            times.append(t.deadline)
        if t.expires_at:
            times.append(t.expires_at)
        if t.status=="scheduled":
            times.append(p["run_at"])
        if t.status=="waiting":
            times.append(w.now()+5)
        if t.status=="pending" and not t.attempts and p.get("reroute"):
            times.append(p["check_at"])
        if t.status in ("need_approval","claimed","pending","running") and p.get("approval_until",0)>w.now() and t.approval_id:
            times.append(p["approval_until"])
    t.wake_at=min(times,default=None)


def timing(t):
    elapsed=0
    start=None
    for event in t.history:
        if event["kind"]=="claimed":
            start=event["at"]
        elif start is not None and event["kind"] in END|{"expired","need_approval","blocked"}:
            elapsed+=max(0,event["at"]-start)
            start=None
    if start is not None:
        elapsed+=max(0,w.now()-start)
    return dict(plan={k:v for k,v in t.plan.items() if k not in ("check_at","approval_until","reminded")},
                duration_seconds=elapsed)


def build(db,owner,agent,data):
    if data.repeat_seconds and data.repeat_seconds<60:
        raise HTTPException(422,"周期至少 1 分钟")
    if data.run_at and data.deadline and data.deadline<=data.run_at:
        raise HTTPException(422,"截止时间需晚于开始时间")
    if data.repeat_seconds and (data.steps or data.depends_on or data.group_id):
        raise HTTPException(422,"周期任务仅支持独立私有任务")
    if data.reroute and (data.group_id or data.steps):
        raise HTTPException(422,"群聊和协作任务需固定负责人")
    if data.client_id.startswith("sys:"):
        raise HTTPException(422,"此任务编号前缀已保留")
    deps=list(dict.fromkeys(data.depends_on))
    if deps:
        found=db.exec(select(w.Task).where(w.Task.owner==owner,w.Task.id.in_(deps))).all()
        if len(found)!=len(deps) or any(t.status in ("failed","cancelled") for t in found):
            raise HTTPException(422,"前置任务无效或已经失败、取消")
    now=w.now()
    start=max(now,data.run_at or now)
    config=policy(db)
    plan=dict(run_at=data.run_at,repeat_seconds=data.repeat_seconds,retries=data.retries,reroute=data.reroute,
              depends_on=deps,check_at=start+config.offline_seconds)
    task=w.Task(owner=owner,title=data.title,body=data.body,agent_id=agent.id,group_id=data.group_id,
                client_id=data.client_id,deadline=data.deadline,priority=data.priority,plan=plan)
    from workflow import configure,configure_child
    configure(db,task,agent,data)
    if data.steps:
        if data.agent_id=="auto":
            raise HTTPException(422,"请明确选择接收子任务结果的汇总助手")
        plan["children"]=[]
        for step in data.steps:
            child_agent=db.exec(select(Agent).where(Agent.owner==owner,Agent.id==step.agent_id)
                                .with_for_update()).first()
            if not child_agent or not eligible(child_agent):
                raise HTTPException(403,"子任务只能交给自己有任务权限的助手")
            if data.group_id:
                from groups import group_members
                if step.agent_id not in group_members(db,data.group_id,owner):
                    raise HTTPException(403,"执行子任务的助手不在群内")
            child=w.Task(owner=owner,**step.model_dump(),client_id="sys:"+w.uid(),priority=data.priority,
                         deadline=data.deadline,group_id=data.group_id,
                         plan=dict(parent_id=task.id,depends_on=deps,run_at=data.run_at,retries=data.retries))
            if data.collaboration:
                configure_child(task,child,len(plan["children"]),data.collaboration.roles)
            child.status="scheduled" if start>now else "waiting" if child.plan["depends_on"] else "pending"
            w.log(child,child.status,"协作子任务已创建")
            plan["children"].append(child.id)
            db.add(child)
    task.status="scheduled" if start>now else "waiting" if deps or data.steps else "pending"
    return task


def eligible(agent):
    return agent and not agent.paused and not agent.archived and agent.token_hash and "tasks" in agent.permissions


def after_event(db,t,kind):
    p=t.plan
    if kind=="need_approval":
        t.plan={**p,"approval_until":w.current(db,t).expires_at}
        set_wake(t)
    if kind=="failed" and p.get("retries",0)>p.get("retried",0):
        if t.approval_id or any(e["kind"] in ("consumed","need_approval") for e in t.history):
            return
        delay=policy(db).retry_seconds
        if t.deadline and t.deadline<=w.now()+delay:
            return
        t.plan={**p,"anchor":p.get("anchor") or p.get("run_at") or t.created_at,"retried":p.get("retried",0)+1,"run_at":w.now()+delay}
        w.release(t,"scheduled")
        w.log(t,"retry",f"失败后等待 {delay} 秒再试，原租约已失效")
    if kind=="done" and p.get("repeat_seconds") and not p.get("stopped"):
        period=p["repeat_seconds"]
        base=p.get("anchor") or p.get("run_at") or t.created_at
        nxt=base+max(1,(w.now()-base)//period+1)*period
        if nxt>253402300799:
            return
        deadline=nxt+max(1,t.deadline-base) if t.deadline else None
        new=w.Task(owner=t.owner,agent_id=t.agent_id,title=t.title,body=t.body,priority=t.priority,
                   status="scheduled",client_id="sys:repeat:"+t.id,deadline=deadline,
                   plan=dict(previous=t.id,run_at=nxt,anchor=nxt,repeat_seconds=period,
                             retries=p.get("retries",0),reroute=p.get("reroute",False),
                             check_at=nxt+policy(db).offline_seconds))
        t.plan={**p,"next_id":new.id}
        w.log(new,"scheduled","上一周期已完成，等待下次执行")
        db.add(new)


def children(db,t):
    ids=t.plan.get("children",[])
    if not ids:
        return []
    return db.exec(select(w.Task).where(w.Task.owner==t.owner,w.Task.id.in_(ids))
                   .order_by(w.Task.id).with_for_update()).all()


def cancel_children(db,t):
    for child in children(db,t):
        if child.status not in END:
            a=w.current(db,child)
            if a and a.status in ("pending","approved"):
                a.status="cancelled"
            if child.plan.get("workflow"):
                child.plan={k:v for k,v in child.plan.items() if k!="inputs"}
            w.release(child,"cancelled")
            w.log(child,"cancelled","主任务已取消，请核对已执行的外部操作")


def dependencies(db,t):
    ids=t.plan.get("depends_on",[])+t.plan.get("children",[])
    if not ids:
        return True
    states=db.exec(select(w.Task.status).where(w.Task.owner==t.owner,w.Task.id.in_(ids))).all()
    if len(states)!=len(ids) or any(s in ("failed","cancelled") for s in states):
        return None
    return all(s=="done" for s in states)


def ready_to_resume(db,t):
    if t.plan.get("run_at",0) and t.plan["run_at"]>w.now() or not dependencies(db,t):
        raise HTTPException(409,"计划时间未到或前置任务未完成")
    if not eligible(db.get(Agent,t.agent_id)):
        raise HTTPException(409,"请先恢复助手及任务权限")
    if t.group_id:
        from groups import group_members
        if t.agent_id not in group_members(db,t.group_id,t.owner):
            raise HTTPException(409,"执行助手已离群")
    share_results(db,t)


def share_results(db,t):
    from workflow import deliver
    if "inputs" in t.plan or deliver(db,t) or not t.plan.get("children"):
        return
    results=[]
    for child in children(db,t):
        event=next(e for e in reversed(child.history) if e["kind"]=="done")
        results.append(dict(title=child.title,message=event["message"],result=event.get("result")))
    t.plan={**t.plan,"inputs":results}

def process(db,t,moment):
    w.expire(db,t)
    if t.status in END:
        set_wake(t)
        return
    if t.deadline and t.deadline<=moment and not t.plan.get("reminded"):
        t.plan={**t.plan,"reminded":True}
        w.log(t,"overdue","任务已超过截止时间，请检查进度或取消任务")
    if t.status=="scheduled" and moment>=t.plan["run_at"]:
        t.status="waiting"
    if t.status=="waiting":
        ready=dependencies(db,t)
        if ready is None:
            t.status="blocked"
            w.log(t,"blocked","前置任务或子任务失败或已取消，请检查依赖")
        elif ready:
            try:
                ready_to_resume(db,t)
            except HTTPException as error:
                t.status="blocked"
                w.log(t,"blocked",error.detail)
            else:
                t.status="pending"
                w.log(t,"released","计划时间与前置条件已满足，等待领取")
    if t.status=="pending" and t.plan.get("reroute") and not t.attempts and moment>=t.plan["check_at"]:
        from operations import dispatch
        agent=db.get(Agent,t.agent_id)
        when=datetime.fromtimestamp(moment,UTC)
        offline=connection_status(agent,when) in ("offline","never")
        if offline:
            try:
                dest=dispatch(db,t.owner,when,t.plan.get("capability",""))
            except HTTPException:
                dest=None
            if dest:
                t.agent_id=dest.id
                t.plan={**t.plan,"reroute":False}
                w.log(t,"reassigned",f"{agent.name} 离线且未领取，已改派给 {dest.name}")
        t.plan={**t.plan,"check_at":moment+policy(db).offline_seconds}
    set_wake(t)


def tick(engine):
    moment=w.now()
    with Session(engine) as db:
        identify(db,auth="planner")
        if db.exec(select(PlatformSettings.maintenance).where(PlatformSettings.id==1)).one():
            return
        if engine.dialect.name=="postgresql":
            owners=db.execute(text("SELECT uid FROM hub_schedule_owners(:now)"),{"now":moment}).scalars().all()
        else:
            owners=db.exec(select(w.Task.owner).where(w.Task.wake_at<=moment).distinct()).all()
    for owner in owners:
        try:
            with Session(engine) as db:
                identify(db,uid=owner)
                account=db.exec(select(Account).where(Account.id==owner,~Account.disabled)
                                .with_for_update(skip_locked=True)).first()
                if not account:
                    continue
                # Match claim lock order: assistants first, then tasks. Recheck wake_at under lock.
                db.exec(select(Agent.id).where(Agent.owner==owner).order_by(Agent.id).with_for_update()).all()
                tasks=db.exec(select(w.Task).where(w.Task.owner==owner,w.Task.wake_at<=moment)
                              .order_by(w.Task.id).with_for_update()).all()
                for t in tasks:
                    process(db,t,moment)
                db.commit()
        except Exception:
            if engine.dialect.name!="postgresql":
                raise
            logging.exception("Task scheduler transaction rolled back")


@asynccontextmanager
async def scheduler(engine):
    async def loop():
        while True:
            try:
                await asyncio.to_thread(tick,engine)
            except Exception:
                logging.exception("Task scheduler unavailable")
            await asyncio.sleep(5)
    task=asyncio.create_task(loop()) if engine.dialect.name=="postgresql" else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)


def make_router(database,current_user):
    router=APIRouter(prefix="/api/v1")
    DB=Annotated[Session,Depends(database,scope="function")]
    User=Annotated[Account,Depends(current_user)]

    @router.post("/tasks/{id}/archive")
    def archive(id:str,data:Archive,user:User,db:DB):
        t=w.locked(db,id,owner=user.id)
        if t.status not in END:
            raise HTTPException(409,"只能归档已结束的任务")
        if bool(t.plan.get("archived"))!=data.archived:
            t.plan={**t.plan,"archived":data.archived}
            w.log(t,"archive","已归档任务与结果" if data.archived else "已移出归档")
        db.commit()
        return w.view(t)

    @router.post("/tasks/{id}/stop-repeat")
    def stop(id:str,user:User,db:DB):
        t=w.locked(db,id,owner=user.id)
        if not t.plan.get("repeat_seconds") or t.status in END:
            raise HTTPException(409,"请在当前未结束的周期任务中操作")
        if not t.plan.get("stopped"):
            t.plan={**t.plan,"stopped":True}
            w.log(t,"stopped","当前任务结束后不再重复")
        db.commit()
        return w.view(t)

    @router.post("/tasks/{id}/template")
    def save_template(id:str,data:SaveTemplate,db:DB,user:User):
        t=w.locked(db,id,owner=user.id)
        if t.group_id:
            raise HTTPException(422,"仅支持私有任务模板")
        steps=[dict(title=c.title,body=c.body,agent_id=c.agent_id) for c in children(db,t)]
        draft=dict(title=t.title,body=t.body,priority=t.priority,agent_id=t.agent_id,steps=steps,
                   repeat_seconds=t.plan.get("repeat_seconds",0),retries=t.plan.get("retries",0),
                   reroute=t.plan.get("reroute",False))
        row=TaskTemplate(owner=user.id,name=data.name,draft=draft)
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409,"同名模板已存在")
        return {"id":row.id}

    @router.get("/task-templates")
    def templates(db:DB,user:User):
        return [dict(id=r.id,name=r.name,draft=r.draft) for r in db.exec(select(TaskTemplate)
                .where(TaskTemplate.owner==user.id).order_by(TaskTemplate.name))]

    @router.post("/task-templates/{id}/delete")
    def remove(id:str,db:DB,user:User):
        item=db.get(TaskTemplate,id,with_for_update=True)
        if not item or item.owner!=user.id:
            raise HTTPException(404,"模板不存在")
        db.delete(item)
        db.commit()
        return {"ok":True}

    return router
