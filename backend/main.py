import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy import delete, text, exists, func
from sqlmodel import SQLModel, Session, create_engine, or_, select

from agents import make_router, make_authenticate
import account_security as security_api
import work
import operations
import planner
import ecosystem
import connectors
import library
import realtime
from starlette.concurrency import run_in_threadpool
import groups
from models import (
    IPBlock, PasswordChange, Appeal, AppealRequest, PlatformSettings, Preferences,
    Account, Credentials, FriendChange, Friendship, FriendView, Handle,
    LoginSession, Message, MessageView, Notification, Profile, Registration, SendMessage,
)
from isolation import identify
from security import digest, dummy_hash, get_password_hash, verify_password

# Uvicorn emits WebSocket paths on its error logger even with --no-access-log.
logging.getLogger("uvicorn.error").addFilter(lambda record: "/api/v1/live/" not in record.getMessage())
COOKIE = "agenthub_session"
TTL = 7 * 86400
engine = create_engine(os.getenv("DATABASE_URL", "sqlite:///agenthub.db"), pool_pre_ping=True, hide_parameters=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("AUTO_CREATE_TABLES", "1") == "1":
        SQLModel.metadata.create_all(engine)
    async with security_api.sender(engine), planner.scheduler(engine), ecosystem.sender(engine):
        yield
    engine.dispose()


app = FastAPI(title="AgentHub", lifespan=lifespan)
api = APIRouter(prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "输入格式或长度不符合要求"}, status_code=422)


@app.middleware("http")
async def protect_session(request: Request, call_next):
    if request.method == "POST" and request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "禁止跨站写入"}, status_code=403)
    started = time.monotonic()
    response = await call_next(request)
    route = getattr(request.scope.get("route"), "path", "")
    if route.startswith("/api/v1/agent/") and request.method in ("GET", "POST"):
        status = response.status_code
        code = response.headers.get("X-Agent-Auth") or ("OK" if status < 400 else f"HTTP_{status}")
        await run_in_threadpool(operations.record_request, engine,
            agent_id=getattr(request.state, "agent_id", None), route=route,
            method=request.method, status=status, code=code, created_at=int(time.time()),
            duration_ms=int((time.monotonic() - started) * 1000))
    response.headers["Cache-Control"] = "no-store"
    return response


def database(request: Request):
    with Session(engine, expire_on_commit=False) as db:
        if request.url.path not in {"/api/v1/site", "/api/v1/branding", "/api/v1/health", "/api/v1/logout"}:
            blocked = exists(IPBlock.address).where(IPBlock.address == security_api.source_ip(request),
                                     IPBlock.expires_at > func.now())
            policy = db.exec(select(PlatformSettings.maintenance, PlatformSettings.maintenance_message,
                                    PlatformSettings.login_limit, blocked).where(PlatformSettings.id == 1)).first()
            if policy and policy[3]:
                raise HTTPException(403, "此网络地址暂时受限")
            request.state.login_limit = policy[2] if policy else 12
            if policy and policy[0]:
                raise HTTPException(503, policy[1] or "系统维护中，请稍后再试",
                                    headers={"Retry-After": "30", "X-AgentHub-Maintenance": "1"})
        yield db


DB = Annotated[Session, Depends(database, scope="function")]


def current_user(request: Request, db: DB) -> Account:
    token = request.cookies.get(COOKIE)
    identify(db, auth=digest(token) if token else "")
    login = db.get(LoginSession, digest(token)) if token else None
    if login and login.expires > time.time():
        user = db.get(Account, login.owner)
        if user and not user.closed and not user.disabled and not user.is_admin:
            if request.headers.get("x-workspace",user.id)!=user.id:
                raise HTTPException(401,"账号已切换")
            identify(db, user.id)
            return user
    raise HTTPException(401, "请先登录")


Me = Annotated[Account, Depends(current_user)]


def device_name(request: Request):
    ua = request.headers.get("user-agent", "")
    system = next((name for name in ("Android", "iPhone", "iPad", "Windows", "Macintosh", "Linux")
                   if name in ua), "未知设备")
    browser = next((name for marker, name in (("Edg/", "Edge"), ("Firefox/", "Firefox"),
                   ("Chrome/", "Chrome"), ("Safari/", "Safari")) if marker in ua), "其他客户端")
    return f"{system} · {browser}"


def sign_in(account: Account, db: DB, response: Response, request: Request):
    identify(db, account.id)
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(device=device_name(request), digest=digest(token), owner=account.id, expires=int(time.time()) + TTL))
    db.commit()
    response.set_cookie(
        COOKIE, token, max_age=TTL, httponly=True, samesite="strict",
        secure=os.getenv("COOKIE_SECURE") == "1", path="/api/v1",
    )
    return account


@api.get("/branding")
def branding(db: DB):
    row = db.execute(text("""
        SELECT agent_api_base, site_name, logo_png, maintenance,
          CASE WHEN maintenance THEN maintenance_message ELSE '' END AS maintenance_message
        FROM platformsettings WHERE id=1
    """)).mappings().first()
    result = dict(row) if row else dict(site_name="AgentHub", logo_png="", maintenance=False, maintenance_message="")
    result["agent_api_base"] = result.get("agent_api_base") or os.getenv("AGENT_IP_BASE", "")
    return result


@api.get("/site")
def site(db: DB):
    config = db.get(PlatformSettings, 1) or PlatformSettings()
    return {"registration_open": config.registration_open, "announcement": config.announcement}


def active_sessions(user, db):
    return db.exec(select(LoginSession).where(LoginSession.owner == user.id,
                   LoginSession.expires > time.time()).order_by(LoginSession.expires.desc())).all()


def session_id(row):
    return digest("device:" + row.digest)[:32]


@api.get("/settings")
def settings(request: Request, user: Me, db: DB):
    current = digest(request.cookies[COOKIE])
    sessions = [{"id": session_id(row), "current": row.digest == current, "device": row.device,
                 "created_at": row.expires - TTL, "expires": row.expires}
                for row in active_sessions(user, db)]
    return {"name": user.name, "signature": user.signature, "allow_requests": user.allow_requests,
            "announcement": site(db)["announcement"], "sessions": sessions}


@api.post("/settings")
def preferences(data: Preferences, request: Request, user: Me, db: DB):
    if data.signature is not None:
        user.signature = data.signature
    user.name = data.name
    user.allow_requests = data.allow_requests
    db.commit()
    return settings(request, user, db)


@api.post("/sessions/{id}/revoke")
def revoke_session(id: str, request: Request, user: Me, db: DB):
    current = digest(request.cookies[COOKIE])
    if id == "others":
        db.exec(delete(LoginSession).where(LoginSession.owner == user.id, LoginSession.digest != current))
    else:
        row = next((r for r in active_sessions(user, db) if session_id(r) == id), None)
        if not row:
            raise HTTPException(404, "登录会话不存在或已过期")
        if row.digest == current:
            raise HTTPException(409, "请使用退出登录结束当前会话")
        db.delete(row)
    db.commit()
    return settings(request, user, db)


@api.get("/health")
def health(db: DB):
    db.exec(select(Account.disabled).limit(1)).first()
    return {"status": "ok"}


@api.post("/register", response_model=Profile)
def register(data: Registration, db: DB, response: Response, request: Request):
    security_api.limits.check(request, "register", 20)
    if not site(db)["registration_open"]:
        raise HTTPException(403, "当前暂停新用户注册")
    if data.password != data.confirm_password:
        raise HTTPException(422, "两次输入的密码不一致")
    if data.id in {"momo", "sysadmin", "qaadmin"}:
        raise HTTPException(409, "此 ID 不可用")
    user = Account(id=data.id, name=data.name, password_hash=get_password_hash(data.password))
    db.add(user)
    try:
        db.flush()
        return sign_in(user, db, response, request)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "该账号已注册")


def verify_identity(data: Credentials, db: Session) -> Account:
    user = db.get(Account, data.id, with_for_update=True)
    valid = verify_password(data.password, user.password_hash if user else dummy_hash)
    if not valid or not user or user.closed or user.is_admin:
        raise HTTPException(401, "账号或密码错误")
    identify(db, user.id)
    return user


@api.post("/login", response_model=Profile)
def login(data: Credentials, db: DB, response: Response, request: Request):
    security_api.limits.check(request, "login", request.state.login_limit, data.id)
    source = security_api.source_ip(request)
    try:
        user = verify_identity(data, db)
    except HTTPException:
        # Failed credentials have no authenticated identity; audit only the attempt.
        security_api.record_login_event(db, data.id, False, reason="invalid_credentials", source=source)
        raise
    if user.disabled:
        security_api.record_login_event(db, user.id, False, reason="disabled", source=source)
        raise HTTPException(403, "账号已封停，请在登录页通过封号申诉查看处理进度。")
    security_api.record_login_event(db, user.id, True, commit=False, source=source)
    return sign_in(user, db, response, request)


def appeal_history(db: Session, user: Account):
    rows = db.exec(select(Appeal).where(Appeal.user_id == user.id)
                   .order_by(Appeal.created_at.desc())).all()
    return {"disabled": user.disabled,
            "appeals": [a.model_dump(exclude={"actor", "user_id"}) for a in rows]}


@api.post("/appeals/status")
def appeal_status(data: Credentials, db: DB, request: Request):
    security_api.limits.check(request, "appeals", 12, data.id)
    return appeal_history(db, verify_identity(data, db))


@api.post("/appeals")
def submit_appeal(data: AppealRequest, db: DB, request: Request):
    security_api.limits.check(request, "appeals", 12, data.id)
    # Serialize with the operator decision. Never issue a session to a banned account.
    user = verify_identity(data, db)
    if not user.disabled:
        raise HTTPException(403, "账号未被封停，无需申诉")
    pending = db.exec(select(Appeal.id).where(
        Appeal.user_id == user.id, Appeal.status == "pending")).first()
    if pending:
        raise HTTPException(409, "已有待处理的申诉，请先查看进度")
    db.add(Appeal(id=secrets.token_hex(16), user_id=user.id, body=data.body))
    db.flush()
    result = appeal_history(db, user)
    db.commit()
    return result


@api.get("/me", response_model=Profile)
def me(user: Me):
    return user


@api.get("/announcement-history")
def history_notices(user: Me, db: DB):
    source = "published_history" if db.get_bind().dialect.name == "postgresql" else "noticehistory WHERE visible"
    return [dict(r) for r in db.execute(text(
        "SELECT id,body,published FROM "+source+" ORDER BY id DESC LIMIT 50")).mappings()]


@api.get("/notifications")
def notifications(user: Me, db: DB):
    # Filter explicitly in addition to database RLS so visibility is also
    # enforced when tests or local runs connect as the table owner.
    rows = db.exec(select(Notification.id, Notification.title, Notification.body,
                          Notification.recipient, Notification.created_at).where(or_(
        Notification.recipient.is_(None), Notification.recipient == user.id,
    )).order_by(Notification.created_at.desc(), Notification.id.desc()).limit(50)).all()
    return [{
        "id": row.id, "title": row.title, "body": row.body,
        "created_at": row.created_at, "broadcast": row.recipient is None,
    } for row in rows]


@api.post("/logout")
def logout(request: Request, response: Response, db: DB):
    token = request.cookies.get(COOKIE)
    identify(db, auth=digest(token) if token else "")
    record = db.get(LoginSession, digest(token)) if token else None
    if record:
        db.delete(record)
        db.commit()
    response.delete_cookie(COOKIE, path="/api/v1")
    return {"ok": True}


@api.get("/users/{id}", response_model=Profile)
def lookup(id: Handle, user: Me, db: DB):
    other = db.get(Account, id)
    if not other or other.closed:
        raise HTTPException(404, "找不到该用户")
    return other


@api.get("/friends", response_model=list[FriendView], response_model_exclude_defaults=True)
def friends(user: Me, db: DB):
    f = Friendship
    rows = db.exec(select(f, Account).join(Account, or_(
        (f.first == user.id) & (f.second == Account.id),
        (f.second == user.id) & (f.first == Account.id),
    )).order_by(Account.id))
    return [
        {"user": other, "signature": other.signature if link.accepted else "", "note": link.note, "status": "friend" if link.accepted else
         "outgoing" if link.requester == user.id else "incoming"}
        for link, other in rows
    ]


@api.post("/friends/{id}")
def change_friend(id: Handle, data: FriendChange, user: Me, db: DB):
    if id == user.id:
        raise HTTPException(400, "不能添加自己")
    other = lookup(id, user, db)
    pair = social.lock_pair(db,user.id,id)
    if data.action in ("request","accept") and social.blocked(db,user.id,id):
        raise HTTPException(403,"当前无法建立好友关系")
    link = db.get(Friendship, pair, with_for_update=True)
    if data.action == "request":
        if not other.allow_requests:
            raise HTTPException(403, "对方已关闭好友申请")
        if link:
            raise HTTPException(409, "已有好友关系或待处理的申请")
        db.add(Friendship(first=pair[0], second=pair[1], requester=user.id, note=data.note))
    else:
        if not link or link.accepted:
            raise HTTPException(409, "没有待处理的申请")
        if (data.action == "withdraw") != (link.requester == user.id):
            raise HTTPException(403, "无权处理此申请")
        if data.action == "accept":
            link.accepted = True
        else:
            db.delete(link)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "好友申请已存在")
    return {"ok": True}


def require_friend(db: Session, sender: str, peer: str):
    link = db.get(Friendship, tuple(sorted((sender, peer))))
    if not link or not link.accepted:
        raise HTTPException(403, "仅好友之间可以私聊")


@api.get("/messages/{id}", response_model=list[MessageView])
def history(id: Handle, user: Me, db: DB):
    require_friend(db, user.id, id)
    from messaging import boundary_id
    return db.exec(select(Message).where(Message.id > boundary_id(db,user.id,"friend",id), or_(
        (Message.sender == user.id) & (Message.recipient == id),
        (Message.sender == id) & (Message.recipient == user.id),
    )).order_by(Message.id)).all()


@api.post("/messages/{id}", response_model=MessageView)
def send(id: Handle, data: SendMessage, user: Me, db: DB):
    require_friend(db, user.id, id)
    msg = Message(sender=user.id, recipient=id, **data.model_dump())
    db.add(msg)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previous = db.exec(select(Message).where(
            Message.sender == user.id, Message.client_id == data.client_id
        )).one_or_none()
        if not previous or previous.recipient != id or previous.body != data.body:
            raise HTTPException(409, "消息编号已用于不同内容")
        return previous
    return msg


@api.post("/password")
def change_password(data: PasswordChange, request: Request, user: Me, db: DB):
    security_api.limits.check(request, "password", 6, user.id)
    account = db.get(Account, user.id, with_for_update=True, populate_existing=True)
    if not account or account.disabled or not verify_password(data.old_password, account.password_hash):
        raise HTTPException(400, "当前密码不正确")
    if data.new_password == data.old_password:
        raise HTTPException(400, "新密码不能与原密码一致")
    account.password_hash = get_password_hash(data.new_password)
    db.execute(delete(security_api.RecoveryCode).where(security_api.RecoveryCode.owner == user.id))
    db.execute(delete(LoginSession).where(
        LoginSession.owner == user.id,
        LoginSession.digest != digest(request.cookies[COOKIE]),
    ))
    db.commit()
    return {"ok": True}


import social
import personal
app.include_router(personal.router(database, current_user, COOKIE))
app.include_router(social.make_router(database,current_user))
app.include_router(planner.make_router(database,current_user))
app.include_router(api)
app.include_router(security_api.make_router(database,current_user,COOKIE))
authenticate = make_authenticate(database)
app.include_router(make_router(database, current_user, authenticate))
app.include_router(work.make_router(database, current_user, authenticate))
app.include_router(groups.make_router(database, current_user, authenticate))

app.include_router(realtime.make_router(database,current_user))
app.include_router(library.make_router(database,current_user,authenticate))
app.include_router(connectors.make_router(database,current_user))
app.include_router(ecosystem.make_router(database,current_user,authenticate))
import messaging
app.include_router(messaging.make_router(database, current_user, authenticate))
