"""Shared conversation ACLs, short-poll mentions and bounded, opt-in discussions."""
from datetime import UTC, datetime
from time import time
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field as Input, StringConstraints
from sqlalchemy import JSON, Column, DateTime, UniqueConstraint
from sqlmodel import Field, SQLModel, Session, select

from agents import Agent, context_boundary, context_limit
from models import Account, Friendship, Handle, Name, SendMessage, PlatformSettings

ACTIVE = {"pending", "running", "summary"}


def uid():
    return uuid4().hex


class Room(SQLModel, table=True):
    bulletin: str = ''
    frozen: bool = False
    id: str = Field(default_factory=uid, primary_key=True)
    owner: str = Field(foreign_key="account.id")
    name: str
    # Null means invited. Otherwise the value is the exclusive visibility boundary.
    users: dict = Field(sa_column=Column(JSON, nullable=False))
    agents: list = Field(sa_column=Column(JSON, nullable=False))
    latest: int = 0
    discussion: str | None = None


class Discussion(SQLModel, table=True):
    id: str = Field(default_factory=uid, primary_key=True)
    group_id: str = Field(foreign_key="room.id")
    initiator: str
    topic: str
    leader_id: str
    agent_ids: list = Field(sa_column=Column(JSON, nullable=False))
    required: list = Field(sa_column=Column(JSON, nullable=False))
    approved: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    status: str = "pending"
    rounds: int
    minutes: int
    round: int = 0
    started: float = Field(default_factory=time)


class GroupMessage(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("group_id", "author", "client_id"),)
    id: int | None = Field(default=None, primary_key=True)
    group_id: str = Field(foreign_key="room.id", index=True)
    sender: str
    agent_id: str | None = None
    author: str
    body: str
    client_id: str
    discussion_id: str | None = Field(default=None, foreign_key="discussion.id")
    user_ids: list | None = Field(default=None, sa_column=Column(JSON))
    targets: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class GroupRequest(SQLModel, table=True):
    source_id: int | None = None
    sender_id: str | None = None
    id: str = Field(default_factory=uid, primary_key=True)
    group_id: str = Field(foreign_key="room.id")
    agent_id: str = Field(foreign_key="agent.id", index=True)
    discussion_id: str | None = Field(default=None, foreign_key="discussion.id", index=True)
    body: str
    kind: str
    round: int = 0
    status: str = "open"
    reply_id: int | None = Field(default=None, foreign_key="groupmessage.id")


AgentId = Annotated[str, StringConstraints(min_length=1, max_length=64)]
Targets = Annotated[list[AgentId], Input(max_length=30)]


class Members(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_ids: list[Handle] = Input(default_factory=list, max_length=100)
    agent_ids: Targets = Input(default_factory=list)


class Bulletin(BaseModel):
    body: str = Input(max_length=500)


class Transfer(BaseModel):
    user_id: Handle


class Dissolve(BaseModel):
    confirm_name: str


class NewRoom(Members):
    name: Name


class Post(SendMessage):
    user_ids: list[Handle] = Input(default_factory=list, max_length=100)
    agent_ids: Targets = Input(default_factory=list)


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    agent_ids: Targets
    leader_id: AgentId
    rounds: int = Input(ge=1, le=5)
    minutes: int = Input(ge=1, le=180)


class Reply(SendMessage):
    request_id: AgentId


def locked(db, group_id):
    room = db.get(Room, group_id, with_for_update=True, populate_existing=True)
    if not room:
        raise HTTPException(404, "群聊不存在")
    return room


def detach(db, room, user_id):
    # Close requests while still a member. PostgreSQL must also be able to
    # see the post-update row until this one transaction commits.
    db.flush()
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy import text
        db.execute(text("SELECT set_config('hub.departing', :room, true)"), {"room": room.id})
    room.users = {u: v for u, v in room.users.items() if u != user_id}


def member(db, group_id, user_id):
    room = locked(db, group_id)
    if room.users.get(user_id) is None:
        raise HTTPException(403, "请先加入该群")
    return room


def group_members(db, group_id, user_id):
    room = member(db, group_id, user_id)
    writable(room)
    return set(room.agents)


def writable(room):
    if room.frozen:
        raise HTTPException(403, "群聊已冻结，仅允许查看历史和退出")


def invite(db, room, actor, data):
    writable(room)
    users = dict(room.users)
    agents = set(room.agents)
    for peer in data.user_ids:
        link = db.get(Friendship, tuple(sorted((actor, peer))))
        if not link or not link.accepted or db.get(Account, peer).disabled:
            raise HTTPException(403, "只能邀请自己的好友")
        users.setdefault(peer, None)
    for aid in data.agent_ids:
        agent = db.get(Agent, aid, with_for_update=True)
        if not agent or agent.owner != actor or not agent.token_hash or agent.paused or "groups" not in agent.permissions:
            raise HTTPException(403, "只能添加自己的有效助手")
        agents.add(aid)
    limits = db.get(PlatformSettings, 1)
    if len(users) > max(limits.group_users, len(room.users)):
        raise HTTPException(409, f"每群最多 {limits.group_users} 人，含群主和待接受的邀请")
    if len(agents) > max(limits.group_agents, len(room.agents)):
        raise HTTPException(409, f"每群最多 {limits.group_agents} 个助手")
    room.users = users
    room.agents = sorted(agents)


def brief(room, user_id):
    return dict(id=room.id, name=room.name, owner=room.owner, frozen=room.frozen,
                status="invited" if room.users[user_id] is None else "joined")


def message_view(msg):
    row = msg.model_dump(include={"id", "sender", "agent_id", "body", "created_at", "discussion_id"})
    return dict(row, user_ids=msg.user_ids or [], agent_ids=msg.targets)


def save(db, room, actor, data, targets=None, discussion_id=None):
    writable(room)
    bot = isinstance(actor, Agent)
    author = ("agent:" if bot else "user:") + actor.id
    users = sorted(set(data.user_ids)) if isinstance(data, Post) else []
    if any(room.users.get(u) is None for u in users):
        raise HTTPException(403, "只能提及已入群的成员")
    existing = db.exec(select(GroupMessage).where(
        GroupMessage.group_id == room.id, GroupMessage.author == author,
        GroupMessage.client_id == data.client_id,
    )).first()
    if existing:
        if bot or existing.body != data.body or existing.targets != targets or (existing.user_ids or []) != users:
            raise HTTPException(409, "重复的消息编号")
        return existing
    msg = GroupMessage(
        group_id=room.id, sender=actor.name if bot else actor.id,
        author=author, agent_id=actor.id if bot else None, body=data.body,
        client_id=data.client_id, user_ids=users, targets=targets or [], discussion_id=discussion_id,
    )
    db.add(msg)
    db.flush()
    room.latest = msg.id
    for aid in targets or []:
        db.add(GroupRequest(group_id=room.id, agent_id=aid, sender_id=actor.id,
                            source_id=msg.id, kind="mention", body=data.body))
    return msg


def mention_history(db, room, agent, cutoff, before, limit):
    # Never infer the original message by body. Old requests have no reliable anchor.
    if not before or not limit:
        return []
    scope = (GroupRequest.group_id == room.id, GroupRequest.agent_id == agent.id,
             GroupRequest.kind == "mention", GroupRequest.source_id > cutoff,
             GroupRequest.source_id < before)
    messages = db.exec(select(GroupMessage).where(
        GroupMessage.group_id == room.id, GroupMessage.discussion_id.is_(None),
        GroupMessage.id > cutoff, GroupMessage.id < before,
        GroupMessage.body != "［消息已撤回］",
        GroupMessage.id.in_(select(GroupRequest.source_id).where(*scope)) |
        GroupMessage.id.in_(select(GroupRequest.reply_id).where(*scope)),
    ).order_by(GroupMessage.id.desc()).limit(limit)).all()
    return reversed(messages)


def active_requests(db, d):
    return db.exec(select(GroupRequest).where(
        GroupRequest.discussion_id == d.id, GroupRequest.status == "open",
    )).all()


def finish(db, d, status):
    d.status = status
    for req in active_requests(db, d):
        req.status = "closed"


def advance(db, d):
    # Evaluate time on every read and write, including late workers after a restart.
    if not d or d.status not in ACTIVE:
        return
    elapsed = time() - d.started
    if elapsed >= d.minutes * 60:
        finish(db, d, "expired")
        return
    if d.status == "pending":
        if set(d.approved) != set(d.required):
            return
        d.started, elapsed = time(), 0
    remaining = active_requests(db, d)
    slot = d.minutes * 60 / (d.rounds + 1)
    if remaining and elapsed < d.round * slot:
        return
    if d.status == "summary":
        finish(db, d, "done")
        return
    for req in remaining:
        req.status = "closed"
    d.round = max(d.round + 1, int(elapsed / slot) + 1)
    summary = d.round > d.rounds
    d.status = "summary" if summary else "running"
    for aid in [d.leader_id] if summary else d.agent_ids:
        db.add(GroupRequest(
            group_id=d.group_id, agent_id=aid, discussion_id=d.id,
            kind="summary" if summary else "turn", round=d.round, body=d.topic,
        ))


def current(db, room):
    if room.discussion:
        d = db.get(Discussion, room.discussion)
        if not room.frozen:
            advance(db, d)
        return d


def validate_targets(db, room, ids):
    writable(room)
    if not set(ids).issubset(room.agents):
        raise HTTPException(403, "目标助手不在群内")
    owners = set()
    for aid in set(ids):
        a = db.get(Agent, aid)
        if not a.token_hash or a.paused or "groups" not in a.permissions or db.get(Account, a.owner).disabled:
            raise HTTPException(409, "所选助手已停用")
        owners.add(a.owner)
    return owners


def make_router(database, current_user, authenticate):
    router = APIRouter(prefix="/api/v1", tags=["groups"])
    DB = Annotated[Session, Depends(database, scope="function")]
    Me = Annotated[Account, Depends(current_user)]
    Bot = Annotated[Agent, Depends(authenticate)]

    @router.get("/groups")
    def listed(db: DB, me: Me):
        return [brief(room, me.id) for room in db.exec(select(Room)) if me.id in room.users]

    @router.post("/groups")
    def create(data: NewRoom, db: DB, me: Me):
        room = Room(name=data.name, owner=me.id, users={me.id: 0}, agents=[])
        invite(db, room, me.id, data)
        db.add(room)
        db.commit()
        return brief(room, me.id)

    @router.post("/groups/{id}/members")
    def add(id: str, data: Members, db: DB, me: Me):
        room = member(db, id, me.id)
        invite(db, room, me.id, data)
        db.commit()
        return brief(room, me.id)

    @router.post("/groups/{id}/accept")
    def accept(id: str, db: DB, me: Me):
        room = locked(db, id)
        if me.id not in room.users or room.users[me.id] is not None:
            raise HTTPException(403, "没有此邀请")
        writable(room)
        room.users = {**room.users, me.id: room.latest}
        db.commit()
        return brief(room, me.id)

    @router.post("/groups/{id}/reject")
    def reject(id: str, db: DB, me: Me):
        room = locked(db, id)
        if me.id not in room.users or room.users[me.id] is not None:
            raise HTTPException(403, "没有此邀请")
        detach(db, room, me.id)
        db.commit()
        return {"ok": True}

    def managed(db,group_id,uid):
        room=member(db,group_id,uid)
        writable(room)
        if room.owner!=uid:
            raise HTTPException(403,"只有群主可以管理")
        return room

    @router.post("/groups/{id}/bulletin")
    def announce(id:str,data:Bulletin,db:DB,me:Me):
        room=managed(db,id,me.id)
        body=data.body.strip()
        if "\x00" in body:
            raise HTTPException(422,"公告含有无效字符")
        if body!=room.bulletin:
            room.bulletin=body
            save(db,room,me,SendMessage(client_id="bulletin-"+uid(),
                 body="【群公告】"+body if body else "群主已撤下公告"),[])
        db.commit()
        return {"ok":True}

    @router.post("/groups/{id}/transfer")
    def transfer(id:str,data:Transfer,db:DB,me:Me):
        room=managed(db,id,me.id)
        target=data.user_id
        if target==me.id or room.users.get(target) is None or db.get(Account,target).disabled:
            raise HTTPException(409,"请选择其他已入群的有效成员")
        room.owner=target
        db.commit()
        return {"ok":True}

    @router.post("/groups/{id}/dissolve")
    def dissolve(id:str,data:Dissolve,db:DB,me:Me):
        room=managed(db,id,me.id)
        if data.confirm_name!=room.name:
            raise HTTPException(422,"请填写完整群名称")
        d=current(db,room)
        if d and d.status in ACTIVE:
            finish(db,d,"stopped")
        for req in db.exec(select(GroupRequest).where(GroupRequest.group_id==id,GroupRequest.status=="open")):
            req.status="closed"
        detach(db,room,me.id)
        room.users={}
        room.agents=[]
        room.discussion=None
        db.commit()
        return {"ok":True}

    @router.post("/groups/{id}/remove")
    def kick(id:str,data:Transfer,db:DB,me:Me):
        room=managed(db,id,me.id)
        if data.user_id not in room.users:
            raise HTTPException(404,"群成员不存在")
        return remove_user(db,room,data.user_id)

    @router.post("/groups/{id}/leave")
    def leave(id: str, db: DB, me: Me):
        return remove_user(db,member(db,id,me.id),me.id)

    def remove_user(db,room,who):
        id=room.id
        if room.owner == who:
            raise HTTPException(409, "群主不能直接退出")
        removed = {a for a in room.agents if db.get(Agent, a).owner == who}
        room.agents = sorted(set(room.agents) - removed)
        d = current(db, room)
        if d and who in d.required:
            if d.status in ACTIVE:
                finish(db, d, "stopped")
            # A later re-invitation must not reveal prior authorization metadata.
            room.discussion = None
        for req in db.exec(select(GroupRequest).where(
            GroupRequest.group_id == id, GroupRequest.agent_id.in_(removed),
            GroupRequest.status == "open",
        )):
            req.status = "closed"
        detach(db, room, who)
        db.commit()
        return {"ok": True}

    @router.get("/groups/{id}")
    def detail(id: str, db: DB, me: Me, include_messages: bool = True):
        room = member(db, id, me.id)
        d = current(db, room)
        users = [dict(id=u, name=db.get(Account, u).name,
                      status="joined" if boundary is not None else "invited")
                 for u, boundary in room.users.items()]
        agents = [db.get(Agent, a).model_dump(include={"id", "name", "owner"})
                  for a in room.agents]
        from messaging import boundary_id
        cutoff = max(room.users[me.id], boundary_id(db, me.id, "group", id))
        messages = []
        if include_messages:
            for msg in db.exec(select(GroupMessage).where(
                GroupMessage.group_id == id, GroupMessage.id > cutoff
            ).order_by(GroupMessage.id)):
                if msg.discussion_id and me.id not in db.get(Discussion, msg.discussion_id).required:
                    continue
                messages.append(message_view(msg))
        db.commit()
        return dict(**brief(room, me.id), bulletin=room.bulletin, users=users, agents=agents, messages=messages,
                    discussion=d if d and me.id in d.required else None)

    @router.post("/groups/{id}/messages")
    def post(id: str, data: Post, db: DB, me: Me):
        room = member(db, id, me.id)
        validate_targets(db, room, data.agent_ids)
        msg = save(db, room, me, data, sorted(set(data.agent_ids)))
        db.commit()
        return message_view(msg)

    @router.post("/groups/{id}/discussions")
    def start(id: str, data: Start, db: DB, me: Me):
        room = member(db, id, me.id)
        old = current(db, room)
        if old and old.status in ACTIVE:
            raise HTTPException(409, "群内已有未结束的讨论")
        if len(set(data.agent_ids)) < 2 or data.leader_id not in data.agent_ids:
            raise HTTPException(422, "至少两名助手，且汇总助手必须参与")
        owners = validate_targets(db, room, data.agent_ids)
        d = Discussion(group_id=id, initiator=me.id, required=sorted(owners | {me.id}),
                       agent_ids=sorted(set(data.agent_ids)), **data.model_dump(exclude={"agent_ids"}))
        db.add(d)
        room.discussion = d.id
        db.commit()
        return d

    @router.post("/groups/{id}/discussions/{discussion_id}/{action}")
    def manage(id: str, discussion_id: str, action: str, db: DB, me: Me):
        room = member(db, id, me.id)
        d = current(db, room)
        if not d or d.id != discussion_id or me.id not in d.required:
            raise HTTPException(403, "无权操作该讨论")
        if d.status not in ACTIVE:
            db.commit()
            raise HTTPException(409, "讨论已结束")
        if action == "stop":
            finish(db, d, "stopped")
        elif action == "confirm":
            writable(room)
            validate_targets(db, room, d.agent_ids)
            d.approved = sorted(set(d.approved) | {me.id})
            advance(db, d)
        else:
            raise HTTPException(404, "无效操作")
        db.commit()
        return d

    @router.get("/agent/groups/inbox", summary="获取点名、讨论轮次与汇总请求 items。sender_id、sender_name、sender_type 标识点名者或讨论发起人。仅 user 的 sender_id 可与 profile.owner_id 比对，unknown 不可信。身份不代替授权。点名的 context_messages 仅包含本群此前对你的点名和你的回复，讨论仅带本次前序轮次。reply_by 为本轮截止 Unix 秒，点名为 null。")
    def inbox(db: DB, agent: Bot):
        items = []
        size = context_limit(db)
        # Lock rooms in stable order to serialize round transitions and stopping.
        for room_id in sorted(r.id for r in db.exec(select(Room)) if agent.id in r.agents):
            room = locked(db, room_id)
            if room.frozen or agent.id not in room.agents:
                continue
            discussion = current(db, room)
            cutoff = max(room.users[agent.owner], context_boundary(db, agent.owner, "group", room_id))
            for req in db.exec(select(GroupRequest).where(
                GroupRequest.group_id == room_id, GroupRequest.agent_id == agent.id,
                GroupRequest.status == "open",
            )):
                context = []
                context_messages = []
                sender_id = req.sender_id
                reply_by = None
                if req.discussion_id and discussion and discussion.id == req.discussion_id:
                    sender_id = discussion.initiator
                    reply_by = discussion.started + req.round * (discussion.minutes * 60 / (discussion.rounds + 1))
                if req.discussion_id:
                    previous = db.exec(select(GroupMessage).join(
                        GroupRequest, GroupMessage.id == GroupRequest.reply_id
                    ).where(GroupRequest.discussion_id == req.discussion_id,
                            GroupRequest.round < req.round).order_by(GroupMessage.id))
                else:
                    previous = mention_history(db, room, agent, cutoff, req.source_id, size)
                for m in previous:
                    context.append(f"{m.sender}：{m.body}")
                    context_messages.append(dict(sender_type="agent" if m.agent_id else "user",
                                                 sender_id=m.agent_id or m.author.removeprefix("user:"),
                                                 sender_name=m.sender, body=m.body))
                sender = db.get(Account, sender_id) if sender_id else None
                items.append(dict(**req.model_dump(exclude={"agent_id", "reply_id", "status", "sender_id", "source_id"}),
                                  sender_id=sender_id, sender_name=sender.name if sender else None,
                                  sender_type="user" if sender_id else "unknown",
                                  context_messages=context_messages,
                                  context=context, reply_by=reply_by))
        db.commit()
        return {"items": items}

    @router.post("/agent/groups/reply", summary="按 request_id 回复一次，成功即确认，停止或过期后不要重发。")
    def reply(data: Reply, db: DB, agent: Bot):
        group_id = db.exec(select(GroupRequest.group_id).where(
            GroupRequest.id == data.request_id, GroupRequest.agent_id == agent.id,
        )).first()
        if not group_id:
            raise HTTPException(404, "回复请求不存在")
        room = locked(db, group_id)
        writable(room)
        if agent.id not in room.agents:
            raise HTTPException(403, "已退出群聊")
        req = db.get(GroupRequest, data.request_id)
        if req.reply_id:
            old = db.get(GroupMessage, req.reply_id)
            if old.client_id != data.client_id or old.body != data.body:
                raise HTTPException(409, "已回复该请求")
            db.commit()
            return message_view(old)
        d = current(db, room)
        if req.status != "open":
            db.commit()
            raise HTTPException(409, "回复请求已失效")
        msg = save(db, room, agent, data, discussion_id=req.discussion_id)
        req.status, req.reply_id = "answered", msg.id
        if req.discussion_id:
            advance(db, d)
        db.commit()
        return message_view(msg)

    return router
