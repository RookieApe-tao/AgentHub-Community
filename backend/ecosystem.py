"""External tools, audit and transactional notification outbox."""
import asyncio
import json
import logging
from pathlib import Path
import shutil
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import event, inspect, text
from sqlmodel import SQLModel, Session, Field, select
from starlette.concurrency import run_in_threadpool

import eco_transport as transport
import work
from agents import Agent
from isolation import identify
from models import Account, PlatformSettings
from security import digest


class EcoGrant(SQLModel, table=True):
    owner: str = Field(primary_key=True)
    target: str = Field(primary_key=True)
    scope: str = Field(primary_key=True)
    stamp: str
    enabled: bool


class EcoDelivery(SQLModel, table=True):
    id: str = Field(primary_key=True)
    owner: str
    target: str
    stamp: str
    event: str
    created_at: int = Field(default_factory=work.now)
    due: int = Field(default_factory=work.now, index=True)
    attempts: int = 0
    state: str = "queued"


class EcoAudit(SQLModel, table=True):
    id: str = Field(default_factory=work.uid, primary_key=True)
    owner: str = Field(index=True)
    target: str
    scope: str
    action: str
    operation: str
    at: int = Field(default_factory=work.now)


def audit(db, owner, target, scope, action, operation=""):
    db.add(EcoAudit(owner=owner, target=target, scope=scope, action=action, operation=operation))


def stopped(db, owner, lock=False):
    row = db.get(EcoGrant, (owner, "", ""), with_for_update=lock)
    return bool(row and row.enabled)


def granted(db, owner, name, scope, endpoint, lock=False):
    grant = db.get(EcoGrant, (owner, name, scope), with_for_update=lock)
    return bool(endpoint and grant and grant.enabled and grant.stamp == endpoint.stamp())


def subscription(kind):
    return "ops" if kind.startswith("ops.") else kind


def enqueue(db, owner, kind, source):
    targets = transport.config().owners.get(owner)
    if not targets or stopped(db, owner):
        return
    for name, endpoint in targets.items():
        if endpoint.kind == "mcp" or not granted(db, owner, name, subscription(kind), endpoint):
            continue
        key = digest(work.canonical([owner, name, kind, source]))
        if not db.get(EcoDelivery, key):
            db.add(EcoDelivery(id=key, owner=owner, target=name, event=kind, stamp=endpoint.stamp()))


@event.listens_for(Session, "before_flush")
def capture(db, *_):
    for t in db.dirty:
        if not isinstance(t, work.Task) or not inspect(t).attrs.history.history.has_changes():
            continue
        if t.status == "need_approval":
            enqueue(db, t.owner, "approval", t.approval_id)
        elif t.status == "failed" or (t.history and t.history[-1]["kind"] == "retry"):
            enqueue(db, t.owner, "failed", [t.id, t.attempts])


def alerts(engine, cfg, path=Path("/metrics/snapshot.json")):
    """Read only numeric snapshots shared with the operator console."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not 0 <= work.now() - data["at"] <= 180:
            return ["ops.stale"]
        with Session(engine) as db:
            limits = db.execute(text(
                "SELECT cpu_warn,memory_warn,disk_warn,backup_hours FROM platformsettings WHERE id=1"
            )).one()
        checks = {
            "ops.cpu": data["cpu"] >= limits.cpu_warn,
            "ops.memory": 100 * (1 - data["available"] / data["memory"]) >= limits.memory_warn,
            "ops.disk": 100 * (1 - data["free"] / data["disk"]) >= limits.disk_warn,
            "ops.backup": not data["latest"] or work.now() - data["latest"] > limits.backup_hours * 3600,
        }
        return [event for event, triggered in checks.items() if triggered]
    except FileNotFoundError:
        if path.parent.exists():
            return ["ops.stale"]
        usage = shutil.disk_usage(".")
        return ["ops.disk"] if usage.used * 100 >= usage.total * cfg.disk_percent else []
    except (ValueError, OSError, TypeError, KeyError, ZeroDivisionError):
        return ["ops.stale"]


def deliver(engine, owner, cfg, warnings=()):
    with Session(engine, expire_on_commit=False) as db:
        identify(db, owner)
        account = db.get(Account, owner, with_for_update=True)
        if not account or account.closed or account.disabled or stopped(db, owner):
            return
        if (db.get(PlatformSettings, 1) or PlatformSettings()).maintenance:
            return
        for kind in warnings:
            enqueue(db, owner, kind, work.now() // 3600)
        d = db.exec(select(EcoDelivery).where(
            EcoDelivery.owner == owner, EcoDelivery.due <= work.now(),
            EcoDelivery.state.in_(("queued", "retry", "sending"))
        ).order_by(EcoDelivery.due).limit(1).with_for_update(skip_locked=True)).first()
        if not d:
            db.commit()
            return
        endpoint = cfg.owners[owner].get(d.target)
        scope = subscription(d.event)
        if not granted(db, owner, d.target, scope, endpoint) or d.stamp != endpoint.stamp():
            d.state = "cancelled"
        elif d.attempts >= cfg.attempts:
            d.state = "failed"
        if d.state in ("cancelled", "failed"):
            db.commit()
            return
        d.attempts += 1
        attempt = d.attempts
        d.state, d.due = "sending", work.now() + 120
        db.commit()
        try:
            transport.notify(endpoint, d)
            state = "sent"
        except Exception:
            state = "failed" if d.attempts >= cfg.attempts else "retry"
        db.get(Account, owner, with_for_update=True)
        row = db.get(EcoDelivery, d.id, populate_existing=True, with_for_update=True)
        if row.state == "sending" and row.attempts == attempt:
            if state == "retry" and (stopped(db, owner) or not granted(db, owner, row.target, scope, endpoint)):
                state = "cancelled"
            row.state = state
            row.due = work.now() + cfg.interval * 2 ** row.attempts
            db.commit()


@asynccontextmanager
async def sender(engine):
    cfg = transport.config()

    async def loop():
        while True:
            try:
                warnings = await run_in_threadpool(alerts, engine, cfg)
            except Exception:
                warnings = ["ops.stale"]
            for owner in cfg.owners:
                try:
                    await run_in_threadpool(deliver, engine, owner, cfg, warnings)
                except Exception:
                    logging.getLogger("uvicorn.error").warning("外部通知队列检查失败")
            await asyncio.sleep(cfg.interval)

    job = asyncio.create_task(loop()) if cfg.owners else None
    try:
        yield
    finally:
        if job:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)


class Grant(work.Strict):
    target: work.Key
    scope: work.Key
    enabled: bool


class Invoke(work.Strict):
    target: work.Key
    lease_id: work.Key
    arguments: dict


def make_router(database, current_user, authenticate):
    router = APIRouter(prefix="/api/v1", tags=["ecosystem"])
    DB = Annotated[Session, Depends(database, scope="function")]
    User = Annotated[Account, Depends(current_user)]
    Bot = Annotated[Agent, Depends(authenticate)]

    @router.get("/ecosystem")
    def overview(db: DB, user: User):
        endpoints = transport.config().owners.get(user.id, {})
        grants = db.exec(select(EcoGrant).where(EcoGrant.owner == user.id, EcoGrant.enabled)).all()
        return {
            "stopped": stopped(db, user.id),
            "targets": [
                dict(name=k, kind=e.kind, tool=e.tool, mode=e.mode, ops=e.ops, cancel=bool(e.stop_tool),
                     scopes=[g.scope for g in grants if g.target == k and g.stamp == e.stamp()])
                for k, e in endpoints.items()
            ],
            "agents": [dict(id=a.id, name=a.name) for a in db.exec(select(Agent).where(
                Agent.owner == user.id, ~Agent.archived))],
            "history": [d.model_dump(exclude={"owner", "stamp"}) for d in db.exec(
                select(EcoDelivery).where(EcoDelivery.owner == user.id)
                .order_by(EcoDelivery.created_at.desc()).limit(50))],
            "audit": db.exec(select(EcoAudit).where(EcoAudit.owner == user.id)
                             .order_by(EcoAudit.at.desc()).limit(50)).all(),
        }

    @router.post("/ecosystem/grant")
    def grant(data: Grant, db: DB, user: User):
        db.get(Account, user.id, with_for_update=True)
        endpoint = transport.config().owners.get(user.id, {}).get(data.target)
        if not endpoint:
            raise HTTPException(404, "没有此接入项")
        if endpoint.kind == "mcp":
            a = db.get(Agent, data.scope)
            if not a or a.owner != user.id or (data.enabled and a.archived):
                raise HTTPException(404, "没有此助手")
        elif data.scope not in ("failed", "approval", "ops") or (data.scope == "ops" and not endpoint.ops):
            raise HTTPException(422, "不支持此订阅")
        db.merge(EcoGrant(owner=user.id, stamp=endpoint.stamp(), **data.model_dump()))
        if not data.enabled:
            cancel(db, user.id, data)
        audit(db, user.id, data.target, data.scope, "授权" if data.enabled else "撤权")
        db.commit()
        return {"ok": True}

    def cancel(db, owner, grant=None):
        q = select(EcoDelivery).where(EcoDelivery.owner == owner, EcoDelivery.state.in_(("retry", "queued")))
        if grant:
            q = q.where(EcoDelivery.target == grant.target,
                        EcoDelivery.event.like("ops.%") if grant.scope == "ops" else EcoDelivery.event == grant.scope)
        for row in db.exec(q.with_for_update()):
            row.state = "cancelled"

    @router.post("/ecosystem/{action}")
    def control(action: Literal["stop", "resume"], db: DB, user: User):
        db.get(Account, user.id, with_for_update=True)
        pause = action == "stop"
        db.merge(EcoGrant(owner=user.id, target="", scope="", enabled=pause, stamp=""))
        if pause:
            cancel(db, user.id)
        audit(db, user.id, "", "", "停止派发" if pause else "恢复派发")
        db.commit()
        return {"stopped": pause}

    @router.post("/ecosystem/stop/{operation}")
    def confirm_stop(operation: str, db: DB, user: User):
        db.get(Account, user.id, with_for_update=True)
        if not stopped(db, user.id):
            raise HTTPException(409, "请先紧急停止派发")
        records = db.exec(select(EcoAudit).where(
            EcoAudit.owner == user.id, EcoAudit.operation == operation)).all()
        sent = next((r for r in records if r.action == "已派发"), None)
        if not sent:
            raise HTTPException(404, "没有此操作")
        if any(r.action in ("执行端确认停止", "执行端已回复") for r in records):
            raise HTTPException(409, "该操作已有执行回执")
        endpoint = transport.config().owners.get(user.id, {}).get(sent.target)
        if (not endpoint or not endpoint.stop_tool or endpoint.kind != "mcp"
                or not granted(db, user.id, sent.target, sent.scope, endpoint, True)):
            raise HTTPException(403, "未配置停止工具或授权已失效")
        audit(db, user.id, sent.target, sent.scope, "请求执行端停止", operation)
        db.commit()
        try:
            confirmed = transport.call(endpoint, {"operation_id": operation}, operation, cancel=True)
        except Exception:
            confirmed = False
        audit(db, user.id, sent.target, sent.scope,
              "执行端确认停止" if confirmed else "执行端未确认停止", operation)
        db.commit()
        return {"confirmed": confirmed}

    @router.post("/agent/tasks/{id}/tool", summary="租约内调用已授权 MCP 工具。写入另需 approvals 和完整匹配的审批，由本接口核销，结果不明禁止重试。")
    def invoke(id: str, data: Invoke, db: DB, agent: Bot):
        owner, name = agent.owner, data.target
        endpoint = transport.config().owners.get(owner, {}).get(name)
        t = work.locked(db, id, agent=agent.id)
        work.check_lease(t, data)
        if (not endpoint or endpoint.kind != "mcp" or stopped(db, owner, True)
                or not granted(db, owner, name, agent.id, endpoint, True)):
            audit(db, owner, name if endpoint else "未配置", agent.id, "拒绝调用", t.id)
            db.commit()
            raise HTTPException(403, "工具未授权或已急停")
        action = dict(type="mcp", target=name, tool=endpoint.tool, arguments=data.arguments)
        expected = work.canonical(action)
        operation = work.uid()
        if endpoint.mode == "write":
            approval = work.current(db, t)
            if ("approvals" not in agent.permissions or not approval or approval.status != "approved"
                    or work.canonical(approval.action) != expected):
                audit(db, owner, name, agent.id, "缺少有效审批", t.id)
                db.commit()
                raise HTTPException(409, "请先申请与本次写入完全一致的审批")
            operation = approval.id
            approval.status, approval.consumed_at = "consumed", work.now()
            t.status = "running"
            work.log(t, "consumed", "工具写入授权已核销", approval_id=operation)
        audit(db, owner, name, agent.id, "已派发", operation)
        # Commit consumption before I/O. Never replay uncertain writes.
        db.commit()
        try:
            content = transport.call(endpoint, data.arguments, operation)
        except Exception:
            audit(db, owner, name, agent.id, "结果未确认", operation)
            db.commit()
            raise HTTPException(502, "调用结果未确认，请核实外部状态") from None
        audit(db, owner, name, agent.id, "执行端已回复", operation)
        db.commit()
        return {"operation": operation, "content": content}

    return router
