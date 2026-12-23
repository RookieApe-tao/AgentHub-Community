"""Account recovery, rate limits, and authenticated browser push."""
import asyncio
import ipaddress
from contextlib import asynccontextmanager
from sqlalchemy import event, select, update, text
import logging
import os
import secrets
import time
from collections import OrderedDict, deque
from datetime import UTC, datetime
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field as Param
from sqlalchemy import Column, ForeignKey, String, delete
from sqlmodel import Field, SQLModel, Session

from models import Account, Handle, LoginEvent, LoginSession
from security import digest, get_password_hash, verify_password

logger = logging.getLogger(__name__)


class RecoveryCode(SQLModel, table=True):
    owner: str = Field(primary_key=True, foreign_key="account.id")
    digest: str


class PushSubscription(SQLModel, table=True):
    session_digest: str = Field(sa_column=Column(String, ForeignKey(
        "loginsession.digest", ondelete="CASCADE"), primary_key=True))
    owner: str = Field(index=True, foreign_key="account.id")
    endpoint: str = Field(unique=True)
    p256dh: str
    auth: str
    pending: bool = False
    attempts: int = 0
    next_attempt: int = 0


def source_ip(req):
    # Both supported reverse proxies overwrite X-Real-IP. Do not trust forwarded chains.
    raw = req.headers.get("x-real-ip") or (req.client.host if req.client else "")
    try:
        ip = ipaddress.ip_address(raw)
        return str(getattr(ip, "ipv4_mapped", None) or ip)
    except ValueError:
        return None


class RateLimits:
    """Bounded, per-process sliding window. X-Real-IP must be overwritten by ingress."""
    def __init__(self):
        self.lock = Lock()
        self.hits = OrderedDict()

    def check(self, req, action, limit, identity=None):
        source = source_ip(req) or "local"
        now = time.monotonic()
        with self.lock:
            for key, cap in [((source, action), limit * 5 if identity else limit),
                             ((source, action, identity), limit)]:
                bucket = self.hits.setdefault(key, deque())
                self.hits.move_to_end(key)
                if len(self.hits) > 20000:
                    self.hits.popitem(last=False)
                while bucket and bucket[0] <= now - 60:
                    bucket.popleft()
                if len(bucket) >= cap:
                    raise HTTPException(429, "操作过于频繁，请稍后重试", headers={
                        "Retry-After": str(int(bucket[0] + 61 - now)),
                    })
                bucket.append(now)
                if identity is None:
                    break


limits = RateLimits()
Password = Annotated[str, Param(min_length=8, max_length=128)]


def record_login_event(db: Session, account_id: str | None, success: bool,
                       method: str = "password", reason: str = "", commit: bool = True, source: str | None = None) -> bool:
    """Append a credential-free authentication result.

    Used for failed logins (the caller re-raises its original HTTP error) and safe to
    call after ``identify``. Never records passwords, tokens or request bodies. The
    default commit is intentional: the failed-login transaction must not hold a lock
    or roll back any unrelated work. An audit write failure never turns a 401/403
    into a 500; it is logged and the helper returns False.
    """
    try:
        db.add(LoginEvent(account_id=(account_id or "")[:64], success=bool(success), source_ip=source,
                          method=(method or "password")[:16], reason=(reason or "")[:32]))
        if commit:
            db.commit()
        return True
    except Exception:
        logger.exception("failed to record login event")
        if commit:
            try:
                db.rollback()
            except Exception:
                logger.exception("failed to roll back login event")
        return False


class Generate(BaseModel):
    password: Password


class Reset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Handle
    code: str = Param(min_length=1, max_length=128)
    new_password: Password
    confirm_password: Password


class Keys(BaseModel):
    auth: str = Param(pattern=r"^[A-Za-z0-9_-]{22}={0,2}$")
    p256dh: str = Param(pattern=r"^[A-Za-z0-9_-]{87}=?$")


class Subscription(BaseModel):
    endpoint: str = Param(max_length=2048, pattern=(
        r"^https://(fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|"
        r"web\.push\.apple\.com|[a-z0-9-]+\.notify\.windows\.com)/[A-Za-z0-9._~:/?&=+%-]+$"
    ))
    keys: Keys


def configured():
    return all(os.getenv(key) for key in ("VAPID_PRIVATE_KEY", "VAPID_PUBLIC_KEY", "VAPID_SUBJECT"))


def make_router(database, current_user, cookie):
    router = APIRouter(prefix="/api/v1")
    DB = Annotated[Session, Depends(database, scope="function")]
    Me = Annotated[Account, Depends(current_user)]

    @router.post("/recovery/generate")
    def generate(data: Generate, user: Me, req: Request, db: DB):
        limits.check(req, "generate", 5, user.id)
        account = db.get(Account, user.id, with_for_update=True, populate_existing=True)
        if not verify_password(data.password, account.password_hash):
            raise HTTPException(400, "当前密码不正确")
        code = secrets.token_urlsafe(24)
        db.merge(RecoveryCode(owner=user.id, digest=digest(code)))
        db.commit()
        return {"code": code}

    @router.post("/recovery/reset")
    def reset(data: Reset, req: Request, db: DB):
        limits.check(req, "reset", 6, data.id)
        if data.new_password != data.confirm_password:
            raise HTTPException(422, "两次输入的密码不一致")
        saved = db.get(RecoveryCode, data.id)
        valid = secrets.compare_digest(saved.digest if saved else "0" * 64, digest(data.code))
        error = HTTPException(400, "账号或恢复码无效")
        if not saved or not valid:
            raise error
        from isolation import identify
        identify(db, data.id)
        user = db.get(Account, data.id, with_for_update=True)
        if not user or user.closed or user.is_admin:
            raise error
        consumed = db.execute(delete(RecoveryCode).where(
            RecoveryCode.owner == data.id, RecoveryCode.digest == digest(data.code)))
        if consumed.rowcount != 1:
            raise error
        user.password_hash = get_password_hash(data.new_password)
        db.execute(delete(LoginSession).where(LoginSession.owner == data.id))
        db.commit()
        return {"ok": True}

    def device(req: Request, db: DB):
        return db.get(PushSubscription, digest(req.cookies[cookie]))

    @router.get("/push/config")
    def config(user: Me, req: Request, db: DB):
        return {"enabled": configured(), "public_key": os.getenv("VAPID_PUBLIC_KEY", ""),
                "subscribed": bool(device(req, db))}

    @router.post("/push/subscribe")
    def subscribe(data: Subscription, user: Me, req: Request, db: DB):
        limits.check(req, "subscribe", 10, user.id)
        if not configured():
            raise HTTPException(503, "服务器尚未启用离线推送")
        db.execute(delete(PushSubscription).where(PushSubscription.endpoint == data.endpoint))
        db.merge(PushSubscription(session_digest=digest(req.cookies[cookie]), owner=user.id,
                                  endpoint=data.endpoint, **data.keys.model_dump()))
        db.commit()
        return {"ok": True}

    @router.post("/push/unsubscribe")
    def unsubscribe(user: Me, req: Request, db: DB):
        sub = device(req, db)
        if sub:
            db.delete(sub)
            db.commit()
        return {"ok": True}

    @router.post("/push/test")
    def push_test(user: Me, req: Request, db: DB):
        limits.check(req, "test", 3, user.id)
        sub = device(req, db)
        if not sub or not configured():
            raise HTTPException(400, "请先开启离线推送")
        sub.pending, sub.next_attempt, sub.attempts = True, 0, 0
        db.commit()
        return {"ok": True}

    return router


@event.listens_for(Session, "before_flush")
def enqueue(session, *_):
    """Coalesce notification requests transactionally; never transmit message text."""
    if not configured():
        return
    from sqlalchemy import inspect
    from agents import Agent, AgentMessage
    from models import Message, Friendship
    from work import Task
    from messaging import ConversationState as State
    audiences = set()
    for row in session.new:
        if isinstance(row, Message):
            audiences.add((row.recipient, "friend", row.sender))
        elif isinstance(row, AgentMessage) and row.sender == "agent":
            audiences.add((session.get(Agent, row.agent_id).owner, "agent", row.agent_id))
        elif isinstance(row, Friendship):
            audiences.add((row.second if row.first == row.requester else row.first, None, None))
    for task in session.dirty:
        if (isinstance(task,Task) and inspect(task).attrs.history.history.has_changes()
                and task.history and task.history[-1].get("kind")=="overdue"):
            audiences.add((task.owner,None,None))
        if isinstance(task, Task) and task.status in {"blocked", "need_approval", "done", "failed"}:
            if inspect(task).attrs.status.history.has_changes():
                audiences.add((task.owner, None, None))
    for owner, kind, peer in audiences:
        stmt = update(PushSubscription).where(PushSubscription.owner == owner)
        if kind and session.get_bind().dialect.name == "postgresql":
            if session.connection().scalar(text("SELECT public.hub_muted(:recipient,:kind,:peer)"),
                                            {"recipient": owner, "kind": kind, "peer": peer}):
                continue
        elif kind:
            stmt = stmt.where(~select(State.owner).where(
                State.owner == owner, State.kind == kind, State.peer == peer, State.muted
            ).exists())
        session.connection().execute(stmt.values(pending=True))


@event.listens_for(Session, "before_flush")
def record_auth(session, *_):
    """Derive auth timestamps/events from ORM inserts without touching response flows.

    A new Account yields a ``register`` event; only explicit password login records
    a successful ``password`` event. Existing rows are never touched, so pre-migration history stays
    unknown instead of being replaced by the migration time. Only ids/methods travel to
    the audit table: no password, token, digest or device string is copied.
    """
    now = datetime.now(UTC)
    for row in list(session.new):
        if isinstance(row, Account):
            if row.created_at is None:
                row.created_at = now
            session.add(LoginEvent(account_id=row.id[:64], occurred_at=now, success=True,
                                   method="register", reason=""))
        elif isinstance(row, LoginSession):
            if row.created_at is None:
                row.created_at = now


def deliver(sub):
    from pywebpush import WebPushException, webpush
    import requests

    class Direct(requests.Session):
        def request(self, *args, **kwargs):
            kwargs["allow_redirects"] = False
            return super().request(*args, **kwargs)

    try:
        with Direct() as http:
            resp = webpush(
                subscription_info={"endpoint": sub.endpoint, "keys": {
                    "auth": sub.auth, "p256dh": sub.p256dh}},
                data="update", timeout=6, ttl=180, requests_session=http,
                vapid_private_key=os.environ["VAPID_PRIVATE_KEY"],
                vapid_claims={"sub": os.environ["VAPID_SUBJECT"]},
            )
            return resp.status_code
    except WebPushException as exc:
        return getattr(exc.response, "status_code", 503)
    except Exception:
        return 503


def drain(engine):
    from isolation import identify
    with Session(engine, expire_on_commit=False) as db:
        identify(db, auth="worker")
        now = int(time.time())
        sub = db.execute(select(PushSubscription).join(
            LoginSession, LoginSession.digest == PushSubscription.session_digest
        ).join(Account, Account.id == PushSubscription.owner).where(
            PushSubscription.pending, PushSubscription.next_attempt <= now,
            LoginSession.expires > now, LoginSession.owner == PushSubscription.owner,
            ~Account.disabled,
        ).order_by(PushSubscription.next_attempt).limit(1).with_for_update(
            of=PushSubscription, skip_locked=True
        )).scalar_one_or_none()
        if not sub:
            return False
        sub.next_attempt = now + 30
        db.commit()
        code = deliver(sub)
        current = db.get(PushSubscription, sub.session_digest, populate_existing=True, with_for_update=True)
        if current and current.endpoint == sub.endpoint:
            if code in {404, 410}:
                db.delete(current)
            elif 200 <= code < 300 or current.attempts >= 3:
                current.pending, current.attempts = False, 0
            else:
                current.attempts += 1
                current.next_attempt = now + 30 * (2 ** current.attempts)
            db.commit()
        return True


@asynccontextmanager
async def sender(engine):
    async def loop():
        while True:
            try:
                if await asyncio.to_thread(drain, engine):
                    continue
            except Exception:
                logging.warning("Push queue unavailable; retrying")
            await asyncio.sleep(4)
    task = asyncio.create_task(loop()) if configured() else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
