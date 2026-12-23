"""Owner-scoped agent controls, routing decisions and request metadata."""
import logging
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Index, func
from sqlmodel import Field, SQLModel, select

from agents import Agent, AgentView, SCOPES, connection_status, public
from work import Task, scan


class AgentRequest(SQLModel, table=True):
    __table_args__ = (Index("ix_request_agent_id", "agent_id", "id"), Index("ix_request_time", "created_at"))
    id: int | None = Field(default=None, primary_key=True)
    agent_id: str | None
    route: str
    method: str
    status: int
    code: str
    created_at: int
    duration_ms: int


def record_request(engine, **metadata):
    # A separate transaction also records rejected requests. Do not retry a
    # successful external action if the diagnostics store is unavailable.
    try:
        with engine.begin() as conn:
            conn.execute(AgentRequest.__table__.insert().inline(), metadata)
    except Exception:
        logging.getLogger("uvicorn.error").warning("Cannot store agent request metadata")


class Manage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["pause", "resume", "archive", "permissions"]
    permissions: list[str] | None = None


BEIJING_OFFSET = 8 * 3600
DAY = 24 * 3600
# The command center timeline translates event kinds without exposing the raw
# history payload (which also carries request digests for idempotency).
ACTION_LABELS = {
    "scheduled":"安排执行","waiting":"等待依赖","overdue":"逾期提醒","retry":"安排重试",
    "reassigned":"离线重派","stopped":"停止重复","archive":"归档变更","released":"开放领取",
    "pending": "创建任务", "claimed": "领取任务", "renew": "续租", "started": "开始执行",
    "progress": "更新进度", "done": "完成任务", "failed": "报告失败", "blocked": "阻塞任务",
    "need_approval": "申请审批", "approved": "批准操作", "rejected": "拒绝操作",
    "expired": "过期处理", "cancelled": "取消任务", "resume": "恢复任务", "consumed": "核销授权",
}
USER_EVENTS = {"pending","stopped","archive", "cancelled", "resume", "approved", "rejected"}
AGENT_EVENTS = {"claimed", "renew", "started", "progress", "done", "failed", "blocked",
                "need_approval", "consumed"}
LOAD_STATUSES = ("pending", "claimed", "running", "need_approval", "blocked")


def now_epoch():
    return int(time.time())


def beijing_day_start(at):
    """Unix timestamp of 00:00 Beijing time on the calendar day that contains at."""
    return (at + BEIJING_OFFSET) // DAY * DAY - BEIJING_OFFSET


def as_utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def summarize(tasks):
    counts = Counter(t.status for t in tasks)
    ended = counts["done"] + counts["failed"]
    current = next((t for t in tasks if t.status in {"claimed", "running"}), None)
    waiting = counts["need_approval"]
    return dict(running=counts["claimed"] + counts["running"], pending=counts["pending"],
                failed=counts["failed"], done=counts["done"],
                success_rate=round(100 * counts["done"] / ended, 1) if ended else None,
                success_rate_scope="all_history",
                current_task={"id": current.id, "title": current.title} if current else None,
                waiting_approval=waiting, approvals=waiting, blocked=counts["blocked"],
                load=sum(counts[s] for s in LOAD_STATUSES))


def dispatch(db, owner, moment=None, capability=""):
    from workflow import rank
    for agent, info in rank(db, owner, capability, moment, lock=True):
        if info["eligible"]:
            return agent
    raise HTTPException(409, "没有可自动派单的助手，请检查任务权限、能力、额度及在线状态，或手动指定助手")


def work_state(agent, tasks, connection):
    """Stable enum: revoked/paused/working/awaiting_approval/blocked/queued/error/offline/idle."""
    if not agent.token_hash:
        return "revoked"
    if agent.paused:
        return "paused"
    for status in ("claimed", "running"):
        if any(t.status == status for t in tasks):
            return "working"
    for status, state in (("need_approval", "awaiting_approval"), ("blocked", "blocked"),
                          ("pending", "queued")):
        if any(t.status == status for t in tasks):
            return state
    # tasks arrive newest first (created_at, id descending).
    if tasks and tasks[0].status == "failed":
        return "error"
    if connection in ("offline", "delayed", "never"):
        return "offline"
    return "idle"


def current_action(state, tasks):
    """Plain-text description of the task that currently defines the work state."""
    prefix = {"working": "正在执行", "awaiting_approval": "等待审批", "blocked": "已阻塞",
              "queued": "待领取", "error": "最近任务失败"}.get(state)
    if not prefix:
        return ""
    if state == "working":
        task = next(t for t in tasks if t.status in ("claimed", "running"))
    elif state == "error":
        task = tasks[0]
    else:
        status = {"awaiting_approval": "need_approval", "blocked": "blocked", "queued": "pending"}[state]
        task = next(t for t in tasks if t.status == status)
    return f"{prefix}：{task.title}"


def offline_minutes(agent, connection, now):
    """Minutes since last_seen for offline/delayed assistants, else None.

    The connection status is derived from last_seen and the advertised poll
    interval, so this is an estimate of when the assistant stopped reporting.
    """
    if connection not in ("offline", "delayed") or not agent.last_seen:
        return None
    return max(0, int((now - as_utc(agent.last_seen).timestamp()) // 60))


def event_entry(task, event, user, names):
    kind = event.get("kind", "")
    if kind in USER_EVENTS:
        actor_kind, actor_id, actor_name = "user", user.id, user.name
    elif kind in AGENT_EVENTS:
        actor_kind, actor_id, actor_name = "agent", task.agent_id, names.get(task.agent_id, "助手")
    else:
        actor_kind, actor_id, actor_name = "system", None, "系统"
    return dict(at=event.get("at", 0), kind=kind, action_label=ACTION_LABELS.get(kind, kind),
                actor_kind=actor_kind, actor_id=actor_id, actor_name=actor_name,
                title=task.title, detail=event.get("message", ""), message=task.title,
                task_id=task.id, agent_id=task.agent_id)




def request_outcome(row):
    """Reading aids derived from the stored status/code (no payload logged)."""
    if row.status < 400:
        return {"auth_result": "认证通过", "failure_stage": None}
    stage = {"AGENT_PAUSED": "助手状态校验", "SCOPE_DENIED": "权限范围校验"}.get(row.code)
    if stage is None:
        if row.status == 401:
            stage = "令牌认证"
        elif row.status == 404:
            stage = "资源查找"
        elif row.status == 422:
            stage = "请求参数校验"
        elif row.status == 429:
            stage = "请求频率限制"
        elif row.status >= 500:
            stage = "服务端处理"
        else:
            stage = "业务校验"
    return {"auth_result": "未通过令牌认证" if row.status == 401 else "认证通过",
            "failure_stage": stage}
def controls(router, DB, Me, Owned):
    @router.post("/agents/{id}/manage", response_model=AgentView)
    def manage(data: Manage, agent: Owned, db: DB):
        if data.action == "permissions":
            if data.permissions is None or not set(data.permissions) <= set(SCOPES):
                raise HTTPException(422, "不支持的助手权限")
            agent.permissions = [s for s in SCOPES if s in data.permissions]
        elif data.action == "archive":
            from groups import Room, GroupRequest, ACTIVE, current, locked
            if db.exec(select(Task.id).where(Task.agent_id == agent.id,
                       Task.status.notin_(["cancelled", "done", "failed"]))).first():
                raise HTTPException(409, "请先结束或取消该助手未完成的任务")
            for entry in db.exec(select(Room).order_by(Room.id)):
                if agent.id not in entry.agents:
                    continue
                room = locked(db, entry.id)
                discussion = current(db, room)
                if discussion and discussion.status in ACTIVE and agent.id in discussion.agent_ids:
                    raise HTTPException(409, "请先停止该助手参与的群讨论")
                room.agents = [aid for aid in room.agents if aid != agent.id]
                for request in db.exec(select(GroupRequest).where(
                        GroupRequest.group_id == room.id, GroupRequest.agent_id == agent.id,
                        GroupRequest.status == "open")):
                    request.status = "closed"
            agent.token_hash = None
            agent.archived = True
            agent.paused = True
        else:
            agent.paused = data.action == "pause"
        db.commit()
        return public(agent)

    @router.get("/agents/{id}/diagnostics")
    def diagnostics(agent: Owned, db: DB):
        requests = db.exec(select(AgentRequest).where(AgentRequest.agent_id == agent.id)
                           .order_by(AgentRequest.id.desc()).limit(50)).all()
        tasks = db.exec(select(Task).where(Task.agent_id == agent.id)).all()
        return dict(agent=public(agent), requests=[{**r.model_dump(exclude={"id", "agent_id"}),
                    **request_outcome(r)} for r in requests], **summarize(tasks))

    @router.get("/command-center")
    def center(db: DB, me: Me):
        now = now_epoch()
        midnight = beijing_day_start(now)
        end = midnight + DAY
        moment = datetime.fromtimestamp(now, UTC)
        owned = db.exec(select(Agent).where(Agent.owner == me.id)).all()
        # Archived assistants stay in the database (tasks and history are kept),
        # but are excluded from the default roster, today's overview and timeline.
        roster = sorted((a for a in owned if not a.archived), key=lambda a: (a.name, a.id))
        names = {a.id: a.name for a in roster}
        active = set(names)
        tasks = [t for t in scan(db, owner=me.id) if t.agent_id in active]
        buckets = defaultdict(list)
        events = []
        completed = issues = 0
        for task in tasks:
            buckets[task.agent_id].append(task)
            done = next((e for e in reversed(task.history) if e.get("kind") == "done"), None)
            if task.status == "done" and done and midnight <= done.get("at", -1) < end:
                completed += 1
            if task.status in ("failed", "blocked") or (task.deadline and task.deadline < now
                    and task.status not in ("done", "cancelled")):
                issues += 1
            for e in task.history:
                if midnight <= e.get("at", -1) < end:
                    events.append(event_entry(task, e, me, names))
        cards = []
        for agent in roster:
            bucket = buckets[agent.id]
            status = connection_status(agent, now=moment)
            state = work_state(agent, bucket, status)
            minutes = offline_minutes(agent, status, now)
            cards.append({**public(agent, now=moment).model_dump(), **summarize(bucket),
                          "work_state": state, "current_action": current_action(state, bucket),
                          "offline_minutes": minutes, "offline_estimate": minutes is not None})
        counts = dict(online=sum(a["status"] == "online" for a in cards), total=len(cards),
                      paused=sum(a["status"] == "paused" for a in cards),
                      running=sum(a["running"] for a in cards), pending=sum(a["pending"] for a in cards),
                      approvals=sum(t.status == "need_approval" for t in tasks),
                      done_today=completed, issues=issues)
        return dict(now=now, agents=cards, counts=counts,
                    activities=sorted(events, key=lambda e: -e["at"])[:40])
