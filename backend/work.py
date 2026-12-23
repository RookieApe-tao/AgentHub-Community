"""Private task leases, append-only history and action-scoped approvals."""
import json
import time
from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from pydantic import Field as Param
from sqlalchemy.exc import IntegrityError
from sqlalchemy import JSON, Column, UniqueConstraint, BigInteger
from sqlmodel import SQLModel, Field, Session, select

from agents import Agent
from models import Account
from security import digest


create_lock = Lock()


def uid():
    return uuid4().hex


def now():
    return int(time.time())


class Task(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("owner", "client_id"),)
    id: str = Field(default_factory=uid, primary_key=True)
    owner: str = Field(foreign_key="account.id", index=True)
    agent_id: str = Field(foreign_key="agent.id", index=True)
    group_id: str | None = Field(default=None, index=True)
    title: str
    body: str
    deadline: int | None = Field(default=None, sa_column=Column(BigInteger))
    priority: str = "normal"
    status: str = "pending"
    created_at: int = Field(default_factory=now)
    client_id: str
    lease_id: str | None = None
    expires_at: int | None = None
    attempts: int = 0
    approval_id: str | None = None
    wake_at: int | None = Field(default=None,sa_column=Column(BigInteger))
    plan: dict = Field(default_factory=dict,sa_column=Column(JSON,nullable=False))
    history: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class Approval(SQLModel, table=True):
    id: str = Field(default_factory=uid, primary_key=True)
    task_id: str = Field(foreign_key="task.id", index=True)
    status: str = "pending"
    message: str
    action: dict = Field(sa_column=Column(JSON, nullable=False))
    created_at: int = Field(default_factory=now)
    expires_at: int
    decided_at: int | None = None
    consumed_at: int | None = None


Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Step(Strict):
    agent_id: Key
    title: Key
    body: Text = ""


class Collaboration(Strict):
    mode: Literal["route", "handoff", "proposal", "compare", "review", "relay", "command"]
    criteria: Text = ""
    roles: list[Key] = Param(default_factory=list,max_length=12)
    proposal_id: Key | None = None
    fields: list[Literal["message","result"]] = Param(default_factory=list,max_length=2)
    files: list[Key] = Param(default_factory=list,max_length=10)
    capability: Annotated[str,StringConstraints(strip_whitespace=True,max_length=64)] = ""


class NewTask(Strict):
    collaboration: Collaboration | None = None
    run_at: int | None = Param(None,gt=0,le=253402300799)
    repeat_seconds: int = Param(0,ge=0,le=31536000)
    retries: int = Param(0,ge=0,le=10)
    reroute: bool = False
    depends_on: list[Key] = Param(default_factory=list,max_length=20)
    steps: list[Step] = Param(default_factory=list,max_length=12)
    title: Key
    body: Text = ""
    agent_id: Key
    group_id: Key | None = None
    deadline: int | None = Param(None, gt=0, le=253402300799)
    priority: Literal["normal", "urgent"] = "normal"
    client_id: Key


class Claim(Strict):
    client_id: Key
    lease_seconds: int = Param(1800, ge=1, le=3600)


class Renew(Claim):
    lease_id: Key


class Event(Strict):
    lease_id: Key
    client_id: Key
    kind: Literal["started", "progress", "done", "failed", "blocked", "need_approval"]
    message: Text
    result: dict | None = None
    action: dict | None = None
    ttl_seconds: int = Param(86400, ge=1, le=604800)


class Consume(Strict):
    lease_id: Key
    client_id: Key
    action: dict


class Note(Strict):
    message: Text = ""


def canonical(data):
    try:
        text = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(422, "参数不可序列化")
    if len(text) > 65536:
        raise HTTPException(422, "操作内容过长")
    return text


def log(t, kind, message, **meta):
    t.history = [*t.history, dict(kind=kind, message=message, at=now(), **meta)]
    from planner import set_wake
    set_wake(t)


def retry(t, scope, data):
    # Internal request digests are never exposed to users or assistants.
    stamp = {"scope": scope, "key": data.client_id, "hash": digest(canonical(data.model_dump()))}
    for event in t.history:
        if event.get("scope") == scope and event.get("key") == data.client_id:
            if event["hash"] != stamp["hash"]:
                raise HTTPException(409, "请求编号已用于不同内容")
            return stamp, event
    return stamp, None


def view(t):
    fields = ("id", "agent_id", "group_id", "title", "body", "priority", "deadline",
              "created_at", "status", "approval_id", "expires_at", "attempts")
    out = {k: getattr(t, k) for k in fields}
    out["history"] = [{k: v for k, v in e.items()
                       if k in ("kind", "message", "at", "result", "approval_id")} for e in t.history]
    from planner import timing
    out.update(timing(t))
    out["origin"] = "user"
    return out


def release(t, status):
    t.status = status
    t.lease_id = t.expires_at = None


def current(db, t):
    return db.get(Approval, t.approval_id) if t.approval_id else None


def expire(db, t):
    a = current(db, t)
    if a and a.status in ("pending", "approved") and a.expires_at <= now():
        a.status = "expired"
        release(t, "blocked")
        log(t, "expired", "审批已过期，需重新确认")
    elif t.expires_at and t.expires_at <= now():
        unsafe = a and a.status == "consumed"
        release(t, "blocked" if unsafe or t.attempts >= 3 else "pending")
        log(t, "expired", "外部操作结果待核实" if unsafe else "领取超时")


def locked(db, task_id, *, owner=None, agent=None):
    query = select(Task).where(Task.id == task_id)
    query = query.where(Task.owner == owner) if owner else query.where(Task.agent_id == agent)
    t = db.exec(query.with_for_update()).one_or_none()
    if not t:
        raise HTTPException(404, "找不到任务")
    expire(db, t)
    return t


def check_lease(t, data):
    if t.status not in ("claimed", "running") or t.lease_id != data.lease_id:
        raise HTTPException(409, "租约失效，请重新同步任务状态")


def scan(db, *, owner=None, agent=None):
    # Lock in ID order to serialize expiry, approval and claim decisions.
    q = select(Task).where(Task.owner == owner if owner else Task.agent_id == agent)
    rows = db.exec(q.order_by(Task.id).with_for_update()).all()
    for t in rows:
        expire(db, t)
    db.commit()
    return sorted(rows, key=lambda t: (t.created_at, t.id), reverse=True)


def make_router(database, current_user, authenticate):
    router = APIRouter(prefix="/api/v1", tags=["work"])
    DB = Annotated[Session, Depends(database, scope="function")]
    User = Annotated[Account, Depends(current_user)]
    Bot = Annotated[Agent, Depends(authenticate)]

    @router.post("/tasks")
    def create(data: NewTask, user: User, db: DB):
        # SQLite ignores FOR UPDATE, so serialize in-process as well. On
        # PostgreSQL the owner row lock and the unique index remain the
        # authority across workers; this lock only closes the local race.
        with create_lock:
            return create_task(data, user, db)

    def create_task(data: NewTask, user: User, db: DB):
        from operations import dispatch
        # Preserve replay hashes for clients predating collaboration.
        payload=data.model_dump(exclude={"collaboration"} if not data.collaboration else set())
        automatic = data.agent_id == "auto"
        from planner import build
        if automatic and data.group_id:
            raise HTTPException(422, "群任务需指定助手")
        # Serialize retries by owner before selecting a candidate.
        db.get(Account, user.id, with_for_update=True)
        old = db.exec(select(Task).where(Task.owner == user.id,
                      Task.client_id == data.client_id)).one_or_none()
        def replay(old):
            if old.history[0].get("request_hash"):
                if digest(canonical(payload))!=old.history[0]["request_hash"]:
                    raise HTTPException(409,"任务编号冲突")
                return view(old)
            if automatic != bool(old.history[0].get("automatic")) or any(
                getattr(old,k,NewTask.model_fields[k].get_default(call_default_factory=True)) != v for k,v in data.model_dump().items()
                if k != "agent_id" or not automatic
            ):
                raise HTTPException(409, "任务编号冲突")
            return view(old)
        if old:
            return replay(old)
        capability=data.collaboration.capability if data.collaboration else ""
        agent = dispatch(db, user.id, capability=capability) if automatic else db.exec(select(Agent).where(
            Agent.id == data.agent_id, Agent.owner == user.id).with_for_update()).one_or_none()
        if not agent or not agent.token_hash or agent.paused or "tasks" not in agent.permissions:
            raise HTTPException(403, "只能指派给自己的可执行任务的助手")
        if data.group_id:
            from groups import group_members
            if agent.id not in group_members(db, data.group_id, user.id):
                raise HTTPException(403, "助手不在群内")
        t = build(db,user.id,agent,data)
        message = f"自动指派给{agent.name}，优先选择负载低、额度充足且最近联系的助手" if automatic else "已指派任务，等待助手领取"
        if t.status=="scheduled":
            message="已安排定时执行"
        elif t.status=="waiting":
            message="等待前置任务完成"
        log(t,t.status,message,automatic=automatic,request_hash=digest(canonical(payload)))
        db.add(t)
        try:
            db.commit()
        except IntegrityError:
            # Another request for the same (owner, client_id) won the race.
            # Re-read it instead of turning an idempotent retry into a 409.
            db.rollback()
            old = db.exec(select(Task).where(Task.owner == user.id,
                          Task.client_id == data.client_id)).one_or_none()
            if old:
                return replay(old)
            raise HTTPException(409, "任务编号冲突")
        return view(t)

    @router.get("/task-routing")
    def routing(user: User, db: DB, capability: str = ""):
        from workflow import rank
        return [info for _,info in rank(db,user.id,capability.strip())]

    @router.post("/agent/tasks/{id}/files/{fid}", summary="在有效租约内下载 plan.files 授权的交接附件，返回二进制，不续租。")
    def read_file(id:str, fid:str, data:Renew, agent:Bot, db:DB):
        from workflow import read_attachment
        t=locked(db,id,agent=agent.id)
        check_lease(t,data)
        return read_attachment(db,t,agent,fid)

    @router.get("/tasks")
    def tasks(user: User, db: DB):
        return [view(t) for t in scan(db, owner=user.id)]

    @router.get("/tasks/{id}")
    def details(id: str, user: User, db: DB):
        t = locked(db, id, owner=user.id)
        db.commit()
        return view(t)

    @router.get("/tasks-linked")
    def linked(user: User, db: DB, group_id: str | None = None, agent_id: str | None = None):
        if bool(group_id) == bool(agent_id):
            raise HTTPException(422, "请选择群或助手")
        q = select(Task.id, Task.title, Task.status).where(Task.owner == user.id)
        if group_id:
            from groups import group_members
            group_members(db, group_id, user.id)
            q = q.where(Task.group_id == group_id)
        else:
            q = q.where(Task.agent_id == agent_id, Task.group_id == None)
        return [dict(id=k, title=title, status=status)
                for k, title, status in db.exec(q.order_by(Task.created_at.desc()).limit(5))]

    @router.get("/work-counts")
    def counts(user: User, db: DB):
        rows = scan(db, owner=user.id)
        return {"overdue":sum(bool(t.deadline and t.deadline<=now() and t.status not in ("done","cancelled","failed")) for t in rows),
                "pending": sum(t.status == "need_approval" for t in rows),
                "blocked": sum(t.status == "blocked" for t in rows)}

    @router.get("/agent/tasks", summary="列出待领取、已领取和运行中的任务数组，只有 pending 可领取。")
    def inbox(agent: Bot, db: DB):
        rows = scan(db, agent=agent.id)
        return [view(t) for t in rows if t.status in ("pending", "claimed", "running")]

    @router.get("/agent/tasks/{id}", summary="复核状态、历史、计划、任务截止时间和租约有效期。")
    def state(id: str, agent: Bot, db: DB):
        t = locked(db, id, agent=agent.id)
        db.commit()
        return view(t)

    @router.post("/agent/tasks/{id}/claim", summary="领取任务并保存 lease_id。已批准操作需核对 approval_id 和 action。")
    def claim(id: str, data: Claim, agent: Bot, db: DB):
        t = locked(db, id, agent=agent.id)
        stamp, prev = retry(t, "claim", data)
        if prev:
            if not t.lease_id or prev["attempt"] != t.attempts:
                raise HTTPException(409, "旧租约已失效")
        else:
            if t.status != "pending":
                raise HTTPException(409, "当前任务不可领取")
            t.status, t.lease_id = "claimed", uid()
            t.expires_at = now() + data.lease_seconds
            t.attempts += 1
            log(t, "claimed", "助手已领取", attempt=t.attempts, **stamp)
        a = current(db, t)
        db.commit()
        return {**view(t), "lease_id": t.lease_id, "action": a.action if a and a.status == "approved" else None}

    @router.post("/agent/tasks/{id}/renew", summary="到期前续租，返回新的 expires_at（Unix 秒）。")
    def renew(id: str, data: Renew, agent: Bot, db: DB):
        t = locked(db, id, agent=agent.id)
        check_lease(t, data)
        stamp, prev = retry(t, "renew", data)
        if not prev:
            t.expires_at = now() + data.lease_seconds
            log(t, "renew", "助手已续租", **stamp)
        db.commit()
        return {"expires_at": t.expires_at}

    @router.post("/agent/tasks/{id}/events", summary="提交进度、结果、阻塞或审批请求。need_approval 另需 approvals，提交后暂停。")
    def event(id: str, data: Event, agent: Bot, db: DB):
        t = locked(db, id, agent=agent.id)
        stamp, prev = retry(t, "events", data)
        if prev:
            return {**view(t), "approval_id": prev.get("approval_id")}
        check_lease(t, data)
        kind = data.kind
        approval = current(db, t)
        if kind == "need_approval":
            if "approvals" not in agent.permissions:
                raise HTTPException(403, "未授权助手申请审批")
            if not data.action or not data.message:
                raise HTTPException(422, "审批需要动作参数和说明")
            if approval and approval.status == "approved":
                approval.status = "superseded"
            a = Approval(task_id=t.id, message=data.message, action=data.action,
                         expires_at=now() + data.ttl_seconds)
            db.add(a)
            t.approval_id = a.id
            release(t, kind)
        elif kind in ("progress", "started"):
            t.status = "running"
        else:
            if approval and approval.status == "approved":
                if kind == "done":
                    raise HTTPException(409, "先核销已批准的操作")
                approval.status = "cancelled"
            release(t, kind)
        log(t, kind, data.message, result=data.result, approval_id=t.approval_id, **stamp)
        from planner import after_event
        after_event(db,t,kind)
        db.commit()
        return view(t)

    @router.post("/tasks/{id}/cancel")
    def cancel(id: str, user: User, db: DB):
        t = locked(db, id, owner=user.id)
        if t.status in ("done", "failed"):
            raise HTTPException(409, "任务已结束")
        if t.status != "cancelled":
            a = current(db, t)
            if a and a.status in ("pending", "approved"):
                a.status = "cancelled"
            from planner import cancel_children
            cancel_children(db,t)
            if t.plan.get("workflow"):
                t.plan={k:v for k,v in t.plan.items() if k not in ("inputs","files")}
            release(t, "cancelled")
            log(t, "cancelled", "已取消。已发生的外部操作请另行核实。")
        db.commit()
        return view(t)

    @router.post("/tasks/{id}/resume")
    def resume(id: str, user: User, db: DB, data: Note | None = None):
        t = locked(db, id, owner=user.id)
        if t.status != "blocked":
            raise HTTPException(409, "仅能恢复被阻塞的任务")
        a = current(db, t)
        if a and a.status == "consumed" and not (data and data.message):
            raise HTTPException(422, "请填写已核实的外部执行结果")
        from planner import ready_to_resume
        ready_to_resume(db,t)
        t.approval_id = None
        release(t, "pending")
        log(t, "resume", data.message if data and data.message else "用户恢复了任务")
        db.commit()
        return view(t)

    @router.get("/approvals")
    def approvals(user: User, db: DB):
        scan(db, owner=user.id)
        q = select(Approval, Task).join(Task).where(Task.owner == user.id)
        return [{**a.model_dump(), "title": t.title, "agent_id": t.agent_id}
                for a, t in db.exec(q.order_by(Approval.created_at.desc()))]

    def pair(db, id, **who):
        task_id = db.exec(select(Approval.task_id).where(Approval.id == id)).one_or_none()
        if not task_id:
            raise HTTPException(404, "找不到审批")
        task = locked(db, task_id, **who)
        if task.approval_id != id:
            raise HTTPException(409, "审批不再有效")
        return task, current(db, task)

    @router.post("/approvals/{id}/{decision}")
    def decide(id: str, decision: Literal["approve", "reject"], user: User, db: DB):
        t, a = pair(db, id, owner=user.id)
        allow = decision == "approve"
        status = "approved" if allow else "rejected"
        if a.status == status:
            return a
        if t.status != "need_approval" or a.status != "pending":
            db.commit()
            raise HTTPException(409, "审批已处理或已过期")
        a.status, a.decided_at = status, now()
        release(t, "pending" if allow else "blocked")
        log(t, status, "已批准本次操作，等待助手重新领取" if allow else "用户已拒绝本次操作", approval_id=id)
        db.commit()
        return a

    @router.post("/agent/approvals/{id}/consume", summary="核销非 MCP 动作，只有首次 execute=true 可执行，operation_id 用作外部幂等键。")
    def consume(id: str, data: Consume, agent: Bot, db: DB):
        t, a = pair(db, id, agent=agent.id)
        check_lease(t, data)
        if a.action.get("type") == "mcp":
            raise HTTPException(409, "MCP 授权请通过工具接口核销")
        stamp, prev = retry(t, "consume", data)
        if prev:
            return {"ok": True, "execute": False, "operation_id": id}
        if a.status != "approved" or canonical(a.action) != canonical(data.action):
            raise HTTPException(409, "授权无效或动作参数不一致")
        a.status, a.consumed_at = "consumed", now()
        t.status = "running"
        log(t, "consumed", "助手已核销操作授权", approval_id=id, **stamp)
        db.commit()
        return {"ok": True, "execute": True, "operation_id": id}

    return router
