"""Owner-confirmed workflows built from normal leased tasks."""
from fastapi import HTTPException
from sqlmodel import select, func

from agents import Agent, as_utc, connection_status
from isolation import identify
from work import Task, log


def rank(db, owner, capability="", moment=None, lock=False):
    from operations import LOAD_STATUSES
    from connectors import Connector
    q=select(Agent).where(Agent.owner==owner, ~Agent.archived).order_by(Agent.id)
    agents=db.exec(q.with_for_update() if lock else q).all()
    load=dict(db.exec(select(Task.agent_id,func.count(Task.id)).where(
        Task.owner==owner,Task.status.in_(LOAD_STATUSES)).group_by(Task.agent_id)).all())
    profiles={r.agent_id:r for r in db.exec(select(Connector).where(Connector.owner==owner))}
    scored=[]
    for agent in agents:
        profile=profiles.get(agent.id)
        quota=profile.remaining if profile else None
        status=connection_status(agent,moment)
        reason=None
        if not agent.token_hash or agent.paused:
            reason="凭证不可用或暂停"
        elif "tasks" not in agent.permissions:
            reason="缺少任务权限"
        elif profile and profile.mode=="api":
            reason="API 连接器仅支持对话"
        elif status not in ("online","manual"):
            reason="未联系或已离线"
        elif capability.casefold() not in agent.capabilities.casefold():
            reason="未声明指定能力"
        elif quota==0:
            reason="额度已用完"
        count=load.get(agent.id,0)
        last=as_utc(agent.last_seen).timestamp() if agent.last_seen else 0
        score=(bool(reason),count,-(quota or 0),-last,agent.id)
        label="手动同步" if status=="manual" else "在线"
        if not reason:
            reason=f"{label} · 负载 {count} · 额度 {quota if quota is not None else '未知'}"
        scored.append((score,agent,dict(id=agent.id,name=agent.name,eligible=not score[0],
            reason=reason,role=profile.role if profile else "",capabilities=agent.capabilities)))
    return [(agent,info) for _,agent,info in sorted(scored,key=lambda x:x[0])]


def validate_file(db,owner,fid):
    from messaging import ChatFile,download
    if db.exec(select(ChatFile.id).where(ChatFile.id==fid,ChatFile.owner==owner)).first() is None:
        raise HTTPException(404,"找不到自己的附件")
    return download(db,fid,owner)


def read_attachment(db,task,agent,fid):
    if "files" not in agent.permissions or fid not in task.plan.get("files",[]):
        raise HTTPException(403,"未授权读取附件")
    # The lease has already been checked against the authenticated bot and
    # locked task. Resolve only the exact owner-approved file, then restore RLS.
    identify(db,uid=task.owner)
    try:
        return validate_file(db,task.owner,fid)
    finally:
        identify(db,uid=agent.owner,bot=agent.id)


def configure(db,task,agent,data):
    c=data.collaboration
    if not c:
        return
    mode=c.mode
    plan=task.plan
    if data.group_id or data.repeat_seconds:
        raise HTTPException(422,"协作计划仅支持单次私有任务")
    if mode=="route":
        if data.steps or c.files or c.fields or not c.capability:
            raise HTTPException(422,"能力派单需填写能力且仅限单任务")
        plan["capability"]=c.capability
        return
    if data.reroute or data.agent_id=="auto":
        raise HTTPException(422,"交接对象必须明确指定，禁止自动重派")
    plan.update(workflow=mode,criteria=c.criteria)
    if mode=="handoff":
        if data.steps or not plan["depends_on"] or not (c.fields or c.files):
            raise HTTPException(422,"请选择前置任务及交接内容")
        if c.files and "files" not in agent.permissions:
            raise HTTPException(403,"接收助手没有附件权限")
        for fid in c.files:
            validate_file(db,task.owner,fid)
        plan.update(fields=c.fields,files=c.files)
        return
    if c.fields or c.files or data.depends_on:
        raise HTTPException(422,"协作流程不混用外部依赖")
    if mode=="proposal":
        if data.steps:
            raise HTTPException(422,"提案阶段禁止派发子任务")
        plan["instruction"]="仅提供计划，勿执行。完成时 result.steps 返回 1 至 12 项，每项包含 title、body、role 和建议的 agent_name。"
        return
    if mode=="command":
        proposal=db.exec(select(Task).where(Task.id==c.proposal_id,Task.owner==task.owner)
                         .with_for_update()).first()
        if not proposal or proposal.plan.get("workflow")!="proposal" or proposal.status!="done":
            raise HTTPException(422,"请先等待指挥官完成提案")
        if proposal.plan.get("confirmed_id"):
            raise HTTPException(409,"该提案已确认")
        proposal.plan={**proposal.plan,"confirmed_id":task.id}
        log(proposal,"confirmed","用户已编辑确认并派发计划")
        plan["proposal_id"]=proposal.id
    if not data.steps or len(c.roles)!=len(data.steps):
        raise HTTPException(422,"请填写每个步骤的角色")
    ids=[s.agent_id for s in data.steps]
    if mode=="review" and (len(ids)<3 or ids[-1]!=ids[0] or ids[0] in ids[1:-1] or not c.criteria):
        raise HTTPException(422,"首尾需由同一作者起草和修订，中间由其他助手按标准评审")
    if mode=="compare" and (len(set(ids))<2 or len(set(ids))!=len(ids)):
        raise HTTPException(422,"并行比较需指定不同助手")
    plan["role"]="汇总"


def configure_child(parent,child,index,roles):
    mode=parent.plan["workflow"]
    child.plan.update(workflow=mode,role=roles[index],criteria=parent.plan["criteria"],position=index+1)
    if mode=="compare":
        child.title,child.body=parent.title,parent.body
    if mode in ("relay","review") and index:
        previous=parent.plan["children"]
        # Reviewers receive the draft independently. The author receives all reviews.
        deps=previous[-1:] if mode=="relay" else previous[:] if index==len(roles)-1 else previous[:1]
        child.plan.update(depends_on=deps,fields=["message","result"])


def deliver(db,t):
    fields=t.plan.get("fields")
    if fields is None:
        return False
    results=[]
    for tid in t.plan["depends_on"]:
        source=db.exec(select(Task).where(Task.owner==t.owner,Task.id==tid,Task.status=="done")).one()
        event=next(e for e in reversed(source.history) if e["kind"]=="done")
        if fields:
            results.append(dict(task_id=tid,title=source.title,**{k:event.get(k) for k in fields}))
    t.plan={**t.plan,"inputs":results}
    return True
