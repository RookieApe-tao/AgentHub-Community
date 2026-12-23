"""Per-user message state. Never grant file access by identifier alone."""
import base64
import binascii
import re
import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ValidationError, ConfigDict, Field as Input
from sqlalchemy import UniqueConstraint, func, event, Column, DateTime
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, SQLModel, Session, select

from agents import Agent, AgentMessage, AgentThread, ThreadSend
from groups import Discussion, GroupMessage, Room, member, save
from models import Account, Friendship, Message, SendMessage, PlatformSettings

Kind = Literal["friend", "agent", "group"]


class ContentRule(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    phrase: str = Field(unique=True)
    enabled: bool = True


class ContentReport(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("owner", "kind", "message_id"),)
    id: int | None = Field(default=None, primary_key=True)
    owner: str = Field(foreign_key="account.id")
    kind: str
    peer: str
    message_id: int
    author: str
    body: str
    reason: str
    status: str = "pending"
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    actor: str | None = None
    reply: str | None = None
    decided_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))


class ReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message_id: int = Input(gt=0, le=2147483647)
    reason: str = Input(min_length=1, max_length=500)


@event.listens_for(Session, "before_flush")
def check_new_messages(session, *_):
    messages = [m for m in session.new if isinstance(m, (Message, AgentMessage, GroupMessage))]
    if not messages:
        return
    rules = session.exec(select(ContentRule.phrase).where(ContentRule.enabled)).all()
    for message in messages:
        body = unicodedata.normalize("NFKC", message.body).casefold()
        if any(rule in body for rule in rules):
            raise HTTPException(422, "消息包含受限内容，请修改后重新发送")


class ConversationState(SQLModel, table=True):
    owner: str = Field(primary_key=True, foreign_key="account.id")
    kind: str = Field(primary_key=True)
    peer: str = Field(primary_key=True)
    pinned: bool = False
    hidden: bool = False
    hidden_at: int = 0
    cleared: int = 0
    marked: bool = False
    read_id: int = 0
    muted: bool = False


class MessageFavorite(SQLModel, table=True):
    owner: str = Field(primary_key=True, foreign_key="account.id")
    kind: str = Field(primary_key=True)
    peer: str = Field(primary_key=True)
    message_id: int = Field(primary_key=True)


class ChatFile(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("owner", "client_id"),)
    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    owner: str = Field(foreign_key="account.id")
    kind: str
    peer: str
    message_id: int
    client_id: str
    name: str
    uploaded: int = Field(default_factory=lambda: int(datetime.now(UTC).timestamp()))
    content: bytes


class StateChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    read_id: int | None = Input(default=None, gt=0)
    muted: bool | None = None
    pinned: bool | None = None
    action: Literal["hide","show","clear","read","unread"] | None = None


class Favorite(BaseModel):
    message_id: int = Input(gt=0)
    saved: bool


class Upload(BaseModel):
    thread_id: str = Input(default="", max_length=32)
    name: str = Input(min_length=1, max_length=128)
    content: str = Input(min_length=1)
    client_id: str = Input(min_length=1, max_length=100)


def validate(payload):
    try:
        data = base64.b64decode(payload.content, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(400, "文件编码错误")
    if not data:
        raise HTTPException(413, "附件不能为空")
    if not re.fullmatch(r"[\w][\w ().-]*\.(?:txt|md|markdown|log|csv|tsv|json|xml|yaml|yml|ini|conf|cfg|html?|pdf|docx|xlsx|png|jpe?g|gif|webp|bmp)", payload.name, re.I):
        raise HTTPException(400, "请使用普通文件名，仅支持 TXT、MD、CSV、JSON、XML、YAML、HTML 等文本，PNG、JPEG、GIF、WebP、BMP 图片及 PDF、DOCX、XLSX")
    ext = payload.name.rsplit(".", 1)[-1].lower()
    valid = {
        "png": data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"),
        "pdf": data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF"),
        "jpg": data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"),
        "gif": data[:6] in (b"GIF87a", b"GIF89a"),
        "webp": data[:4] == b"RIFF" and data[8:12] == b"WEBP",
        "bmp": data[:2] == b"BM",
    }
    if ext in ("docx","xlsx"):
        from extract import office
        office(data,ext)
        valid[ext] = True
    from extract import TEXT_EXT
    if ext in TEXT_EXT:
        try:
            valid[ext] = "\x00" not in data.decode("utf-8")
        except UnicodeDecodeError:
            valid[ext] = False
    if not valid.get("jpg" if ext == "jpeg" else ext):
        raise HTTPException(400, "文件内容与扩展名不匹配")
    from file_guard import inspect_upload
    inspect_upload(data, ext)
    return data


def access(db, owner, kind, peer):
    if kind == "group":
        return member(db, peer, owner)
    if kind == "agent":
        agent = db.get(Agent, peer, with_for_update=True)
        if agent and agent.owner == owner:
            return agent
    if kind == "friend":
        pair = db.get(Friendship, tuple(sorted((owner, peer))))
        if pair and pair.accepted:
            return pair
    raise HTTPException(403, "无法访问会话")


def boundary_id(db, owner, kind, peer):
    state = db.get(ConversationState, (owner, kind, peer))
    return state.cleared if state else 0


def latest_id(db, owner, kind, peer):
    if kind == "group":
        room = member(db, peer, owner)
        for mid, did in db.exec(select(GroupMessage.id, GroupMessage.discussion_id).where(
                GroupMessage.group_id == peer, GroupMessage.id > room.users[owner]).order_by(GroupMessage.id.desc())):
            if not did or owner in db.get(Discussion, did).required:
                return mid
        return 0
    if kind == "friend":
        query = select(func.max(Message.id)).where(
            ((Message.sender == owner) & (Message.recipient == peer)) |
            ((Message.sender == peer) & (Message.recipient == owner)))
    else:
        query = select(func.max(AgentMessage.id)).where(AgentMessage.agent_id == peer)
    return db.exec(query).one() or 0


class Search(BaseModel):
    query: str = Input(min_length=1,max_length=100)


class HistoryPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    before: int | None = Input(None, gt=0)
    thread_id: str = Input("", max_length=32)
    query: str = Input("", max_length=100)


def history_page(db, owner, kind, peer, data):
    target = access(db, owner, kind, peer)
    cutoff = boundary_id(db, owner, kind, peer)
    if kind == "agent":
        model = AgentMessage
        scope = (model.agent_id == peer) & (model.thread_id == data.thread_id)
    elif kind == "group":
        model = GroupMessage
        cutoff = max(cutoff, target.users[owner])
        scope = model.group_id == peer
    else:
        model = Message
        scope = ((model.sender == owner) & (model.recipient == peer)) | (
            (model.sender == peer) & (model.recipient == owner))
    stmt = select(model).where(scope, model.id > cutoff).order_by(model.id.desc())
    if data.query:
        stmt = stmt.where(func.lower(model.body).contains(data.query.lower(), autoescape=True))
    before = data.before
    rows = []
    # Private discussion rows must not count toward the page size or reveal their IDs.
    allowed = {}
    fields = {"id", "sender", "body", "created_at"}
    if kind == "group":
        fields.update({"agent_id", "discussion_id"})
    elif kind == "agent":
        fields.add("thread_id")
    while len(rows) < 21:
        size = 21 - len(rows)
        batch = db.exec((stmt.where(model.id < before) if before else stmt).limit(size)).all()
        for msg in batch:
            if kind == "group" and msg.discussion_id:
                if msg.discussion_id not in allowed:
                    allowed[msg.discussion_id] = owner in db.get(Discussion, msg.discussion_id).required
                if not allowed[msg.discussion_id]:
                    continue
            rows.append(msg.model_dump(include=fields))
        if len(batch) < size:
            break
        before = batch[-1].id
    return {"items": rows[:20][::-1], "has_more": len(rows) > 20, "cutoff": cutoff}


class Recall(BaseModel):
    message_id: int = Input(gt=0, le=2147483647)


class Forward(Recall):
    kind: Kind
    peer: str = Input(min_length=1,max_length=128)
    client_id: str = Input(pattern=r"^[a-zA-Z0-9-]{1,90}$")


def visible(db, owner, kind, peer, mid):
    target = access(db, owner, kind, peer)
    if mid <= boundary_id(db, owner, kind, peer):
        raise HTTPException(404, "无法访问消息")
    if kind == "friend":
        msg = db.get(Message, mid)
        if msg and {msg.sender, msg.recipient} == {owner, peer}:
            return msg
    elif kind == "agent":
        msg = db.get(AgentMessage, mid)
        if msg and msg.agent_id == peer:
            return msg
    else:
        msg = db.get(GroupMessage, mid)
        if msg and msg.group_id == peer and mid > target.users[owner]:
            if not msg.discussion_id or owner in db.get(Discussion, msg.discussion_id).required:
                return msg
    raise HTTPException(404, "无法访问消息")


def send_file(db, owner, kind, peer, payload, bot=False):
    target = access(db, owner, kind, peer)
    if kind == "agent" and not target.token_hash:
        raise HTTPException(409, "助手令牌已吊销")
    if kind == "agent" and (target.paused or target.archived):
        raise HTTPException(409, "助手不可用")
    from agents import require_thread
    require_thread(db, peer if kind=="agent" else "", payload.thread_id)
    content = validate(payload)
    key = ("bot:" + peer + ":" if bot else "user:") + payload.client_id
    prior = db.exec(select(ChatFile).where(
        ChatFile.owner == owner, ChatFile.client_id == key
    )).first()
    if prior:
        if (prior.kind, prior.peer, prior.name, prior.content) != (kind, peer, payload.name, content):
            raise HTTPException(409, "附件编号冲突")
        if getattr(visible(db, owner, kind, peer, prior.message_id), "thread_id", "") != payload.thread_id:
            raise HTTPException(409, "附件会话冲突")
        return {"id": prior.id, "message_id": prior.message_id}
    limit = db.exec(select(PlatformSettings.upload_kib).where(PlatformSettings.id == 1)).one()
    if len(content) > limit * 1024:
        raise HTTPException(413, f"单个附件不能超过 {limit} KiB")
    file = ChatFile(owner=owner, kind=kind, peer=peer, name=payload.name,
                    content=content, client_id=key)
    message = SendMessage(body=f"[附件:{file.id}] {file.name}", client_id="file:"+file.id)
    if kind == "group":
        msg = save(db, target, db.get(Account, owner), message, [])
    elif kind == "friend":
        msg = Message(sender=owner, recipient=peer, **message.model_dump())
    else:
        msg = AgentMessage(agent_id=peer, thread_id=payload.thread_id, sender="agent" if bot else "user", **message.model_dump())
    try:
        db.add(msg)
        db.flush()
        file.message_id = msg.id
        db.add(file)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if str(exc.orig).splitlines()[0] == "upload_frequency_exceeded":
            raise HTTPException(429, "上传过于频繁，请稍后再试")
        if str(exc.orig).splitlines()[0] == "attachment_quota_exceeded":
            raise HTTPException(413, "账号附件空间不足，请联系管理员调整配额")
        raise HTTPException(409, "请使用相同编号重试")
    return {"id": file.id, "message_id": msg.id}


def download(db, fid, owner, agent=None):
    file = db.get(ChatFile, fid)
    if not file or (agent and (file.kind != "agent" or file.peer != agent.id)):
        raise HTTPException(404, "找不到附件")
    peer = file.peer
    if file.kind == "friend" and file.peer == owner:
        peer = file.owner
    msg = visible(db, owner, file.kind, peer, file.message_id)
    if not msg.body.startswith(f"[附件:{fid}] "):
        raise HTTPException(404, "附件已撤回")
    return Response(file.content, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(file.name, safe=""),
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
    })


def make_router(database, current_user, authenticate):
    router = APIRouter(prefix="/api/v1")
    DB = Annotated[Session, Depends(database, scope="function")]
    Me = Annotated[Account, Depends(current_user)]
    Bot = Annotated[Agent, Depends(authenticate)]

    @router.get("/upload-limit")
    def upload_limit(db: DB, me: Me):
        return {"upload_kib": db.get(PlatformSettings, 1).upload_kib}

    @router.post("/conversations/{kind}/{peer}/history")
    def history(kind: Kind, peer: str, data: HistoryPage, db: DB, me: Me):
        return history_page(db, me.id, kind, peer, data)

    @router.get("/conversations/agent/{peer}/thread/{mid}")
    def locate_thread(peer: str, mid: int, db: DB, me: Me):
        return {"thread_id": visible(db, me.id, "agent", peer, mid).thread_id}

    @router.post("/history-search")
    def search(data: Search, db: DB, me: Me):
        results=[]
        for kind,model,scope in [
            ("friend",Message,(Message.recipient==me.id)|(Message.sender==me.id)),
            ("agent",AgentMessage,AgentMessage.agent_id.in_(select(Agent.id).where(Agent.owner==me.id,~Agent.archived))),
            ("group",GroupMessage,GroupMessage.group_id.in_([r.id for r in db.exec(select(Room)) if r.users.get(me.id) is not None])),
        ]:
            query=select(model).where(scope,model.body!="［消息已撤回］",
                func.lower(model.body).contains(data.query.lower(),autoescape=True)).order_by(model.id.desc()).limit(150)
            for msg in db.exec(query):
                if kind=="friend":
                    peer=msg.sender if msg.recipient==me.id else msg.recipient
                else:
                    peer=msg.agent_id if kind=="agent" else msg.group_id
                state=db.get(ConversationState,(me.id,kind,peer))
                try:
                    visible(db,me.id,kind,peer,msg.id)
                    if state and state.hidden and latest_id(db,me.id,kind,peer)<=state.hidden_at:
                        continue
                except HTTPException:
                    continue
                pos=max(0,msg.body.lower().find(data.query.lower())-35)
                results.append(dict(kind=kind,peer=peer,id=msg.id,body=msg.body[pos:pos+150],created_at=msg.created_at))
        return sorted(results,key=lambda r:r["created_at"].timestamp(),reverse=True)[:100]

    @router.get("/conversations")
    def list_states(db: DB, me: Me):
        rows = {(s.kind, s.peer): dict(kind=s.kind, peer=s.peer, muted=s.muted,
                read_id=s.read_id, unread=0, pinned=s.pinned, marked=s.marked, hidden=s.hidden, hidden_at=s.hidden_at) for s in db.exec(
                    select(ConversationState).where(ConversationState.owner == me.id))}
        def add(kind, peer, count):
            row = rows.setdefault((kind, peer), dict(kind=kind, peer=peer, muted=False, read_id=0))
            row["unread"] = count

        for kind, cls, key, condition in [
            ("friend", Message, Message.sender, Message.recipient == me.id),
            ("agent", AgentMessage, AgentMessage.agent_id,
             (AgentMessage.sender == "agent") & (AgentMessage.thread_id=="") & AgentMessage.agent_id.in_(
                 select(Agent.id).where(Agent.owner == me.id))),
        ]:
            state = ConversationState
            query = select(key, func.count(cls.id)).outerjoin(state,
                (state.kind == kind) & (state.peer == key) & (state.owner == me.id)
            ).where(condition, cls.id > func.coalesce(state.read_id, 0)).group_by(key)
            for peer, count in db.exec(query):
                add(kind, peer, count)
        threads = select(AgentThread,func.count(AgentMessage.id)).outerjoin(AgentMessage,
            (AgentMessage.thread_id==AgentThread.id) & (AgentMessage.id>AgentThread.read_id) &
            (AgentMessage.sender=="agent")).where(AgentThread.agent_id.in_(
                select(Agent.id).where(Agent.owner==me.id,~Agent.archived))).group_by(AgentThread.id)
        for thread,count in db.exec(threads):
            row=rows.setdefault(("agent",thread.agent_id),dict(kind="agent",peer=thread.agent_id,muted=False,read_id=0,unread=0))
            row.setdefault("threads",{})[thread.id]=dict(read_id=thread.read_id,unread=count)
            row["unread"]+=count
        for room in db.exec(select(Room)):
            if room.users.get(me.id) is None:
                rows.pop(("group", room.id), None)
                continue
            boundary = max(room.users[me.id], rows.get(("group", room.id), {}).get("read_id", 0))
            if room.latest <= boundary:
                continue
            groups = db.exec(select(GroupMessage.discussion_id, func.count(GroupMessage.id)).where(
                GroupMessage.group_id == room.id, GroupMessage.author != "user:"+me.id,
                GroupMessage.id > boundary).group_by(GroupMessage.discussion_id))
            add("group", room.id, sum(n for did,n in groups if not did or me.id in db.get(Discussion,did).required))
        for (kind,peer), row in rows.items():
            if row.get("hidden"):
                try:
                    row["hidden"] = latest_id(db,me.id,kind,peer) <= row["hidden_at"]
                except HTTPException:
                    pass
            row.pop("hidden_at",None)
        return list(rows.values())

    @router.post("/conversations/{kind}/{peer}")
    def change(kind: Kind, peer: str, data: StateChange, db: DB, me: Me):
        access(db, me.id, kind, peer)
        if data.read_id:
            reading=visible(db, me.id, kind, peer, data.read_id)
        state = db.get(ConversationState, (me.id, kind, peer), with_for_update=True)
        if not state:
            state = ConversationState(owner=me.id, kind=kind, peer=peer)
        if data.muted is not None:
            state.muted = data.muted
        if data.pinned is not None:
            state.pinned = data.pinned
        if data.action in ("clear", "hide", "read"):
            last = latest_id(db,me.id,kind,peer)
            if data.action != "hide":
                if kind=="agent":
                    for thread in db.exec(select(AgentThread).where(AgentThread.agent_id==peer)):
                        thread.read_id=max(thread.read_id,last)
                state.read_id = max(state.read_id,last)
                state.marked = False
            if data.action != "read":
                state.hidden = True
                state.hidden_at = last
                state.pinned = False
            if data.action == "clear":
                state.cleared = max(state.cleared,last)
        if data.action == "show":
            state.hidden = False
        if data.action == "unread":
            state.marked = True
        if data.read_id:
            state.marked = False
            if kind=="agent" and reading.thread_id:
                thread=db.get(AgentThread,reading.thread_id)
                thread.read_id=max(thread.read_id,data.read_id)
            else:
                state.read_id=max(state.read_id,data.read_id)
        db.add(state)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "会话更新冲突，请重试")
        return state

    @router.post("/conversations/{kind}/{peer}/forward")
    def forward(background: BackgroundTasks, kind: Kind, peer: str, data: Forward, db: DB, me: Me):
        source = visible(db, me.id, kind, peer, data.message_id)
        dest = access(db, me.id, data.kind, data.peer)
        if data.kind == "agent" and (dest.archived or dest.paused or not dest.token_hash):
            raise HTTPException(409,"目标助手不可用")
        if source.body == "［消息已撤回］":
            raise HTTPException(409,"消息已撤回")
        key = "forward-"+data.client_id
        match = re.match(r"^\[附件:([a-f0-9]{32})\] ",source.body)
        if match:
            file = db.get(ChatFile,match[1])
            if not file or file.kind!=kind or file.message_id!=source.id:
                raise HTTPException(404,"附件不可用")
            payload = Upload(name=file.name,content=base64.b64encode(file.content).decode(),client_id=key)
            return send_file(db,me.id,data.kind,data.peer,payload)
        if len(source.body)>4000:
            raise HTTPException(422,"转发最多支持 4000 字，请复制所需片段")
        msg = SendMessage(client_id=key,body=source.body)
        if data.kind=="group":
            sent = save(db,dest,me,msg,[])
        elif data.kind=="agent":
            from agents import record
            sent = record(db,dest,"user",ThreadSend(**msg.model_dump()),background)
            return {"message_id":sent.id}
        else:
            sent = db.exec(select(Message).where(Message.sender==me.id,Message.client_id==key)).first()
            if sent and (sent.body!=source.body or sent.recipient!=data.peer):
                raise HTTPException(409,"转发编号已使用")
            if not sent:
                sent = Message(sender=me.id,recipient=data.peer,**msg.model_dump())
                db.add(sent)
        try:
            db.flush()
            mid = sent.id
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409,"转发编号冲突")
        return {"message_id":mid}

    @router.post("/conversations/{kind}/{peer}/recall")
    def recall(kind: Kind, peer: str, data: Recall, db: DB, me: Me):
        msg = visible(db, me.id, kind, peer, data.message_id)
        db.refresh(msg, with_for_update=True)
        if kind == "group":
            from groups import writable
            writable(member(db, peer, me.id))
            if msg.targets or msg.user_ids or msg.discussion_id:
                raise HTTPException(409,"已发起的助手请求或讨论不能撤回")
            mine = msg.author == "user:"+me.id
        elif kind == "agent":
            mine = msg.sender == "user"
            if msg.acked:
                raise HTTPException(409,"助手已确认接收，不能撤回")
            msg.acked = True
        else:
            mine = msg.sender == me.id
        if not mine:
            raise HTTPException(403,"只能撤回自己发送的消息")
        msg.body = "［消息已撤回］"
        db.commit()
        return {"ok":True}

    @router.post("/conversations/{kind}/{peer}/favorite")
    def star(kind: Kind, peer: str, data: Favorite, db: DB, me: Me):
        visible(db, me.id, kind, peer, data.message_id)
        mark = db.get(MessageFavorite, (me.id, kind, peer, data.message_id))
        if not mark and data.saved:
            db.add(MessageFavorite(owner=me.id,kind=kind,peer=peer,message_id=data.message_id))
        elif mark and not data.saved:
            db.delete(mark)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        return {"ok":True}

    @router.post("/conversations/{kind}/{peer}/report")
    def report(kind: Kind, peer: str, data: ReportInput, db: DB, me: Me):
        reason = data.reason.strip()
        if not reason or "\x00" in reason:
            raise HTTPException(422, "请填写举报原因")
        msg = visible(db, me.id, kind, peer, data.message_id)
        if kind == "group":
            author = msg.author
        elif kind == "agent" and msg.sender == "agent":
            author = "agent:" + peer
        else:
            author = "user:" + (me.id if kind == "agent" else msg.sender)
        if author == "user:" + me.id:
            raise HTTPException(400, "不能举报自己发送的消息")
        row = ContentReport(owner=me.id, kind=kind, peer=peer, message_id=data.message_id,
                            author=author, body=msg.body, reason=reason, created_at=datetime.now(UTC))
        db.add(row)
        try:
            db.flush()
            rid = row.id
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "你已举报过这条消息")
        return {"id": rid, "status": "pending"}

    @router.get("/favorites")
    def favorites(db: DB, me: Me):
        entries=[]
        for mark in db.exec(select(MessageFavorite).where(MessageFavorite.owner == me.id)
                            .order_by(MessageFavorite.kind, MessageFavorite.peer)):
            try:
                msg=visible(db, me.id,mark.kind,mark.peer,mark.message_id)
            except HTTPException:
                continue
            entries.append(dict(kind=mark.kind,peer=mark.peer,id=msg.id,
                                body=msg.body,created_at=msg.created_at))
        return sorted(entries,key=lambda item:item["created_at"],reverse=True)

    def upload_size(db: DB):
        return db.exec(select(PlatformSettings.upload_kib).where(PlatformSettings.id == 1)).one()

    async def read_upload(request: Request, kib: int = Depends(upload_size)):
        # Authenticate first. Bound both fixed-length and chunked JSON before decoding.
        budget = 4 * ((kib * 1024 + 2) // 3) + 8192
        too_large = HTTPException(413, f"单个附件不能超过 {kib} KiB")
        if int(request.headers.get("content-length", "0")) > budget:
            raise too_large
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > budget:
                raise too_large
            raw.extend(chunk)
        try:
            payload = await run_in_threadpool(Upload.model_validate_json, raw)
            if len(payload.content) > 4 * ((kib * 1024 + 2) // 3):
                raise too_large
            return payload
        except ValidationError:
            raise HTTPException(422, "附件请求格式不正确") from None

    @router.post("/conversations/{kind}/{peer}/files")
    def upload(kind: Kind, peer: str, db: DB, me: Me, data: Upload = Depends(read_upload)):
        return send_file(db,me.id,kind,peer,data)

    @router.get("/files/{fid}/text")
    def preview(fid:str, db: DB, me: Me):
        from extract import extract
        download(db,fid,me.id)
        return {"text":extract(db.get(ChatFile,fid))}

    @router.get("/files/{fid}")
    def file(fid:str, db: DB, me: Me):
        return download(db,fid,me.id)

    @router.post("/agent/files", summary="向指定私聊会话上传 Base64 附件，受站点类型、大小和频率限制。",
                 openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": Upload.model_json_schema()}}}})
    def bot_upload(db: DB, agent: Bot, data: Upload = Depends(read_upload)):
        return send_file(db,agent.owner,"agent",agent.id,data,True)

    @router.get("/agent/files/{fid}", summary="按消息中的附件 ID 下载授权文件，返回二进制。")
    def bot_file(fid:str, db: DB, agent: Bot):
        return download(db,fid,agent.owner,agent)

    return router
