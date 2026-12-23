"""Owner-managed assistants and their short-poll private inboxes."""
import logging
import agent_discovery
import re
import secrets
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, PositiveInt
from pydantic import Field as PydanticField
from sqlalchemy import JSON, Column, DateTime, Index, UniqueConstraint, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, select

from models import Account, MessageView, Name, SendMessage, PlatformSettings
from security import digest
from isolation import identify


SCOPES = ("chat", "send", "groups", "tasks", "approvals", "files")


class Agent(SQLModel, table=True):
    paused: bool = False
    archived: bool = False
    permissions: list[str] = Field(default_factory=lambda: list(SCOPES), sa_column=Column(JSON, nullable=False))
    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    owner: str = Field(foreign_key="account.id", index=True)
    name: str
    platform: str = ""
    capabilities: str = ""
    poll_seconds: int = 0
    token_hash: str | None = Field(default=None, unique=True)
    last_seen: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


class AgentThread(SQLModel, table=True):
    read_id: int = 0
    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    agent_id: str = Field(foreign_key="agent.id", index=True)
    name: str


class ThreadName(BaseModel):
    name: Name


class ThreadSend(SendMessage):
    thread_id: str = PydanticField(default="", max_length=32)


class ThreadMessage(MessageView):
    thread_id: str = ""


def require_thread(db, agent_id, thread_id):
    if thread_id:
        row = db.get(AgentThread, thread_id)
        if not row or row.agent_id != agent_id:
            raise HTTPException(404, "助手会话不存在")
        return row


class AgentMessage(SQLModel, table=True):
    thread_id: str = ""
    __table_args__ = (
        UniqueConstraint("agent_id", "sender", "client_id"),
        Index("ix_agent_inbox", "agent_id", "sender", "acked", "id"),
    )
    id: int | None = Field(default=None, primary_key=True)
    agent_id: str = Field(foreign_key="agent.id")
    sender: str
    body: str
    client_id: str
    acked: bool = False
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class AgentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name


class AgentCard(AgentCreate):
    platform: str = PydanticField(max_length=40)
    capabilities: str = PydanticField(max_length=240)
    poll_seconds: Literal[0, 15, 30, 60, 300, 600, 900, 1800, 3600]


class AgentView(AgentCard):
    id: str
    paused: bool
    permissions: list[str]
    status: str
    active: bool
    last_seen: datetime | None


class AgentSecret(BaseModel):
    agent: AgentView
    token: str


class Ack(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    event_ids: list[PositiveInt] = PydanticField(min_length=1, max_length=100)


class InboxMessage(ThreadMessage):
    context_messages: list[MessageView]


class Inbox(BaseModel):
    items: list[InboxMessage]


def context_limit(db):
    from sqlalchemy import text
    turns = db.execute(text("SELECT ai_turns FROM opspolicy WHERE id=1")).scalar_one()
    return min(12, 2 * turns)


def context_boundary(db, owner, kind, peer):
    from messaging import boundary_id
    from sqlalchemy import text
    if db.get_bind().dialect.name == "postgresql":
        return db.execute(text("SELECT cleared FROM agent_context_cutoffs WHERE kind=:kind AND peer=:peer"),
                          {"kind": kind, "peer": peer}).scalar_one_or_none() or 0
    return boundary_id(db, owner, kind, peer)


def private_context(db, agent_id, item, boundary, limit):
    from connectors import Generation
    from sqlalchemy import String, cast, column, table

    if not limit:
        return []
    # The bot cannot read the owner's generation table under PostgreSQL RLS.
    if db.get_bind().dialect.name == "postgresql":
        jobs = table("agent_context_exclusions", column("prompt"), column("answer"), column("thread_id")).c
        scope = jobs.thread_id == item.thread_id
    else:
        jobs = Generation
        scope = (jobs.agent_id == agent_id) & (jobs.thread_id == item.thread_id)
    prompts = select(jobs.prompt).where(scope)
    if db.exec(prompts.where(jobs.prompt == item.id)).first() is not None:
        return []
    rows = db.exec(select(AgentMessage).where(
        AgentMessage.agent_id == agent_id, AgentMessage.thread_id == item.thread_id,
        AgentMessage.id > boundary, AgentMessage.id < item.id,
        AgentMessage.body != "［消息已撤回］",
        AgentMessage.id.not_in(prompts),
        AgentMessage.id.not_in(select(jobs.answer).where(scope, jobs.answer.is_not(None))),
        (AgentMessage.sender != "agent") | AgentMessage.client_id.not_in(
            select("answer." + cast(jobs.prompt, String)).where(scope)),
    ).order_by(AgentMessage.id.desc()).limit(limit)).all()
    return [MessageView.model_validate(row, from_attributes=True) for row in reversed(rows)]


def as_utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def connection_status(agent, now=None):
    if not agent.token_hash:
        return "revoked"
    if agent.paused:
        return "paused"
    if not agent.last_seen:
        return "never"
    now = now or datetime.now(UTC)
    age = max(0.0, (now - as_utc(agent.last_seen)).total_seconds())
    if not agent.poll_seconds:
        return "manual" if age <= 86400 else "offline"
    if age <= agent.poll_seconds * 2:
        return "online"
    return "delayed" if age <= agent.poll_seconds * 4 else "offline"


def public(agent: Agent, now=None):
    return AgentView(
        id=agent.id, name=agent.name, platform=agent.platform,
        capabilities=agent.capabilities, poll_seconds=agent.poll_seconds,
        status=connection_status(agent, now), paused=agent.paused, permissions=agent.permissions,
        active=agent.token_hash is not None, last_seen=agent.last_seen,
    )


def issue(db: Session, agent: Agent):
    token = "ah_" + secrets.token_urlsafe(32)
    agent.token_hash = digest(token)
    agent.last_seen = None
    db.add(agent)
    db.commit()
    return AgentSecret(agent=public(agent), token=token)


def record(db: Session, agent: Agent, sender: Literal["user", "agent"], data: ThreadSend, background=None):
    require_thread(db, agent.id, data.thread_id)
    # The caller has locked this agent, so pending delivery IDs are ordered per inbox.
    previous = db.exec(select(AgentMessage).where(
        AgentMessage.agent_id == agent.id,
        AgentMessage.sender == sender,
        AgentMessage.client_id == data.client_id,
    )).one_or_none()
    if previous:
        if previous.body != data.body or previous.thread_id != data.thread_id:
            raise HTTPException(409, "消息编号已用于不同内容")
        db.commit()
        return previous
    msg = AgentMessage(agent_id=agent.id, sender=sender, **data.model_dump())
    db.add(msg)
    if background is not None:
        from connectors import enqueue
        enqueue(db, agent, msg, background)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "消息编号冲突")
    return msg


def make_authenticate(database):
    DB = Annotated[Session, Depends(database, scope="function")]
    bearer = HTTPBearer(auto_error=False)

    def reject(code, reason):
        # Log only the classification. Never include client-supplied fields.
        logging.getLogger("uvicorn.error").info("Agent auth rejected: %s", code)
        raise HTTPException(401, f"{code} · {reason}", headers={
            "WWW-Authenticate": "Bearer", "X-Agent-Auth": code,
        })

    def authenticate(request: Request, db: DB,
                     auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
        fields = request.headers.getlist("authorization")
        if not fields:
            reject("AUTH_MISSING", "服务器没有收到 Authorization 请求头")
        if len(fields) != 1 or auth is None:
            reject("AUTH_SCHEME", "只发送一个 Authorization 请求头，使用 Bearer 加空格和令牌")
        if not re.fullmatch(r"ah_[A-Za-z0-9_-]{43}", auth.credentials):
            reject("TOKEN_FORMAT", "令牌格式不正确，请检查重复的 Bearer、引号、占位符或截断")
        hashed = digest(auth.credentials)
        identify(db, auth=hashed)
        agent = db.exec(select(Agent).join(Account).where(
            Agent.token_hash == hashed,
            ~Account.closed,
            Account.disabled == False,  # noqa: E712
        ).with_for_update(of=Agent)).one_or_none()
        if agent is None:
            reject("TOKEN_INVALID", "未匹配到可用令牌，请核对站点、最新令牌及账号状态")
        identify(db, agent.owner, agent.id)
        request.state.agent_id = agent.id
        if agent.paused or agent.archived:
            reason = "助手已归档，令牌已失效" if agent.archived else "助手已暂停，请由所有者恢复后再请求"
            raise HTTPException(403, reason, headers={"X-Agent-Auth": "AGENT_PAUSED"})
        route = request.scope["route"].path.split("/agent/", 1)[1]
        category = route.split("/", 1)[0]
        required = agent_discovery.required_scopes(route, request.method)
        if required is None or not set(required).issubset(agent.permissions):
            raise HTTPException(403, "助手没有此操作权限", headers={"X-Agent-Auth": "SCOPE_DENIED"})
        if category != "check":
            agent.last_seen = datetime.now(UTC)
        return agent

    return authenticate


def make_router(database, current_user, authenticate) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["agents"])
    DB = Annotated[Session, Depends(database, scope="function")]
    Me = Annotated[Account, Depends(current_user)]

    def owned(id: str, db: DB, me: Me):
        agent = db.exec(select(Agent).where(
            Agent.id == id, Agent.owner == me.id, ~Agent.archived
        ).with_for_update()).one_or_none()
        if agent is None:
            raise HTTPException(404, "助手不存在")
        return agent

    Owned = Annotated[Agent, Depends(owned)]
    Calling = Annotated[Agent, Depends(authenticate)]

    @router.get("/agents", response_model=list[AgentView])
    def list_agents(db: DB, me: Me):
        agents = db.exec(select(Agent).where(Agent.owner == me.id, ~Agent.archived).order_by(Agent.name, Agent.id))
        return [public(agent) for agent in agents]

    @router.post("/agents", response_model=AgentSecret)
    def create(data: AgentCreate, db: DB, me: Me):
        limit = db.get(PlatformSettings, 1).agent_limit
        if limit is not None:
            # Serialize count and insert across workers for this owner.
            db.exec(select(Account.id).where(Account.id == me.id).with_for_update()).one()
            count = db.exec(select(func.count()).select_from(Agent).where(
                Agent.owner == me.id, ~Agent.archived)).one()
            if count >= limit:
                raise HTTPException(409, f"账号助手上限为 {limit} 个，请先归档不用的助手或联系管理员")
        return issue(db, Agent(owner=me.id, name=data.name))

    @router.post("/agents/{id}/card", response_model=AgentView)
    def edit_card(data: AgentCard, agent: Owned, db: DB):
        agent.name = data.name
        agent.platform = data.platform.strip()
        agent.capabilities = data.capabilities.strip()
        agent.poll_seconds = data.poll_seconds
        db.commit()
        return public(agent)

    @router.post("/agents/{id}/rotate", response_model=AgentSecret)
    def rotate(agent: Owned, db: DB):
        return issue(db, agent)

    @router.post("/agents/{id}/revoke")
    def revoke(agent: Owned, db: DB):
        agent.token_hash = None
        db.commit()
        return {"ok": True}

    @router.get("/agents/{id}/guide")
    def owner_guide(agent: Owned):
        return agent_discovery.guide(agent.id, "{{BASE}}")

    @router.get("/agents/{id}/threads")
    def threads(agent: Owned, db: DB):
        return db.exec(select(AgentThread).where(AgentThread.agent_id == agent.id).order_by(AgentThread.name)).all()

    @router.post("/agents/{id}/threads")
    def create_thread(data: ThreadName, agent: Owned, db: DB):
        row = AgentThread(agent_id=agent.id, name=data.name)
        db.add(row)
        db.commit()
        return row

    @router.post("/agents/{id}/threads/{tid}")
    def rename_thread(tid: str, data: ThreadName, agent: Owned, db: DB):
        row = require_thread(db, agent.id, tid)
        row.name = data.name
        db.commit()
        return row

    @router.get("/agents/{id}/messages", response_model=list[ThreadMessage])
    def history(agent: Owned, db: DB):
        from messaging import boundary_id
        return db.exec(select(AgentMessage).where(
            AgentMessage.id > boundary_id(db,agent.owner,"agent",agent.id),
            AgentMessage.agent_id == agent.id
        ).order_by(AgentMessage.id)).all()

    @router.post("/agents/{id}/messages", response_model=ThreadMessage)
    def user_message(background: BackgroundTasks, data: ThreadSend, agent: Owned, db: DB):
        if not agent.token_hash:
            raise HTTPException(409, "令牌已吊销，请先重新签发")
        if agent.paused:
            raise HTTPException(409, "助手已暂停，请先恢复")
        return record(db, agent, "user", data, background)

    @router.post("/agent/messages", summary="发送私聊或主动汇报。回复时回传 thread_id，接入测试与对比用 answer.消息ID 去重。", response_model=ThreadMessage)
    def assistant_message(data: ThreadSend, agent: Calling, db: DB):
        return record(db, agent, "agent", data)

    @router.get("/agent/check", summary="验证令牌，返回 id 和 name，不更新最近联系时间。")
    def check(agent: Calling):
        return {"id": agent.id, "name": agent.name}

    @router.get("/agent/profile", summary="每轮读取助手身份、所属账号 owner_id、权限、sync_interval_seconds（秒，0 表示无指定周期）及 discovery_version。比较 guide_version，不一致时 GET /agent/guide。")
    def profile(request: Request, agent: Calling, db: DB, guide_version: str = Query("", max_length=128)):
        db.commit()
        return {"id": agent.id, "name": agent.name, "owner_id": agent.owner, "poll_seconds": agent.poll_seconds,
                "guide_version": agent_discovery.GUIDE_VERSION, "guide_url": "/agent/guide",
                "guide_update_required": guide_version != agent_discovery.GUIDE_VERSION,
                "discovery_version": agent_discovery.version(request.app, agent.permissions),
                "sync_interval_seconds": agent.poll_seconds,
                "permissions": agent.permissions, "platform": agent.platform, "capabilities": agent.capabilities}

    @router.get("/agent/guide", summary="首次接入或 profile.guide_version 变化时读取最新接入教程，成功应用 instructions 后保存 version。")
    def guide(agent: Calling, db: DB):
        db.commit()
        # Keep the existing verified origin. Never derive a credential destination from Host.
        return agent_discovery.guide(agent.id, "<当前已验证的 API 根地址>")

    @router.get("/agent/discovery", summary="读取助手接口、参数与权限要求。allowed 仅表示通过基础权限检查，仍需满足资源、租约和审批条件。")
    def discovery(request: Request, agent: Calling, db: DB):
        db.commit()
        scopes = set(agent.permissions)
        return {"version": agent_discovery.version(request.app, scopes),
                "guide_version": agent_discovery.GUIDE_VERSION, "guide_url": "/agent/guide",
                "permissions": agent.permissions,
                "endpoints": [dict(item, allowed=set(item["required_permissions"]).issubset(scopes))
                              for item in agent_discovery.catalog(request.app)]}

    @router.get("/agent/inbox", summary="按 ID 顺序读取未确认私聊。context_messages 是同一 thread_id 的历史消息，按时间正序，仅作背景。", response_model=Inbox)
    def inbox(agent: Calling, db: DB, limit: int = Query(20, ge=1, le=100)):
        items = db.exec(select(AgentMessage).where(
            AgentMessage.agent_id == agent.id,
            AgentMessage.sender == "user",
            AgentMessage.acked == False,  # noqa: E712
        ).order_by(AgentMessage.id).limit(limit)).all()
        result = []
        if items:
            cutoff = context_boundary(db, agent.owner, "agent", agent.id)
            size = context_limit(db)
            for item in items:
                history = private_context(db, agent.id, item, cutoff, size)
                result.append(InboxMessage(**item.model_dump(), context_messages=history))
        db.commit()
        return {"items": result}

    @router.post("/agent/inbox/ack", summary="可靠保存后批量确认消息 ID，可重复确认，不代表工作已完成。")
    def ack(data: Ack, agent: Calling, db: DB):
        ids = set(data.event_ids)
        items = db.exec(select(AgentMessage).where(
            AgentMessage.agent_id == agent.id,
            AgentMessage.sender == "user",
            AgentMessage.id.in_(ids),
        )).all()
        if len(items) != len(ids):
            raise HTTPException(404, "收件箱中未找到指定消息")
        for item in items:
            item.acked = True
        db.commit()
        return {"ok": True}

    from operations import controls
    controls(router, DB, Me, Owned)
    return router
