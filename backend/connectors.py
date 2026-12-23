"""Owner-authorized chat completion adapters. Never expose provider credentials."""
import json
import os
import time
import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field as Input, SecretStr
from sqlalchemy import Column, BigInteger, Index, text as sql_text
from sqlmodel import SQLModel, Field, Session, select

from agents import Agent, AgentMessage, as_utc
from isolation import identify
from models import Account, PlatformSettings, SendMessage


def now():
    return int(time.time())


class Connector(SQLModel, table=True):
    agent_id: str = Field(primary_key=True, foreign_key="agent.id")
    owner: str
    mode: str = "manual"
    provider: str = ""
    model: str = ""
    role: str = ""
    team: str = ""
    tags: str = ""
    stream: bool = True
    encrypted: str = ""
    remaining: int | None = None
    reset: str = ""
    updated: int = 0
    revision: str = ""


class ConnectorAudit(SQLModel, table=True):
    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True)
    agent_id: str
    owner: str
    action: str
    created: int = Field(default_factory=now)


class Generation(SQLModel, table=True):
    __table_args__ = (Index("ix_generation_thread", "agent_id", "thread_id", "prompt"),)
    prompt: int = Field(primary_key=True, foreign_key="agentmessage.id")
    owner: str
    agent_id: str
    thread_id: str
    revision: str
    source: str
    state: str = "running"
    isolated: bool = False
    seq: int = 0
    partial: str = ""
    answer: int | None = None
    error: str = ""
    tokens: int | None = None
    cost: str = ""
    started: int = Field(default_factory=now)
    duration: int | None = Field(default=None, sa_column=Column(BigInteger))


class Configure(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["manual", "poll", "api", "local"]
    provider: str = Input(default="", max_length=80)
    model: str = Input(default="", max_length=100)
    role: str = Input(default="", max_length=500)
    team: str = Input(default="", max_length=40)
    tags: str = Input(default="", max_length=100)
    stream: bool = True
    secret: SecretStr | None = Input(default=None, max_length=1024)


class Batch(BaseModel):
    action: Literal["pause", "resume"]
    ids: list[str] = Input(min_length=1, max_length=50)


def providers():
    # Only operators set the exact HTTPS endpoint. The client supplies an alias.
    try:
        data = json.loads(os.getenv("HUB_CONNECTORS") or "{}")
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, str) and
                urlsplit(v).scheme == "https" and urlsplit(v).hostname and
                not (urlsplit(v).username or urlsplit(v).query or urlsplit(v).fragment)}
    except ValueError:
        return {}


def cipher():
    try:
        return Fernet(os.environ["HUB_CONNECTOR_KEY"].encode())
    except (KeyError, ValueError):
        raise HTTPException(503, "运营方尚未启用连接器密钥保护")


def owned(db, uid, aid, lock=True):
    query = select(Agent).where(Agent.id == aid, Agent.owner == uid, ~Agent.archived)
    agent = db.exec(query.with_for_update() if lock else query).first()
    if not agent:
        raise HTTPException(404, "助手不存在")
    return agent


def available(agent):
    return agent.token_hash and not agent.paused and {"chat", "send"} <= set(agent.permissions)


def enqueue(db, agent, msg, background, test=False):
    config = db.get(Connector, agent.id)
    active = bool(config and config.mode == "api")
    if not (test or active):
        return
    if not available(agent):
        raise HTTPException(409, "请检查暂停状态、令牌和私信收发权限")
    if active:
        if config.provider not in providers():
            raise HTTPException(409, "平台不可用，请重新配置")
        if db.exec(select(Generation.prompt).where(
            Generation.agent_id == agent.id, Generation.thread_id == msg.thread_id,
            Generation.state == "running", Generation.started >= now()-160
        ).limit(1)).first():
            raise HTTPException(409, "本会话正在生成，请等待结束或先停止")
        msg.acked = True
    db.flush()
    job = Generation(owner=agent.owner, agent_id=agent.id, thread_id=msg.thread_id,
                     prompt=msg.id, revision=config.revision if active else "",
                     source=f"{config.provider} · {config.model}" if active else "助手收件箱",
                     isolated=test, state="running" if active else "waiting")
    db.add(job)
    if active:
        background.add_task(generate, db.get_bind(), agent.owner, agent.id, msg.id, agent.token_hash)


def packets(url, secret, payload):
    # Do not follow redirects, log response bodies or propagate provider errors.
    with httpx.Client(timeout=25, trust_env=False) as client:
        with client.stream("POST", url, headers={"Authorization": "Bearer " + secret,
                           "Accept-Encoding": "identity"}, json=payload) as response:
            response.raise_for_status()
            yield None, response.headers
            data = b""
            total = 0
            for chunk in response.iter_raw():
                total += len(chunk)
                if total > 2_000_000:
                    raise ValueError
                data += chunk
                while payload["stream"] and b"\n" in data:
                    line, data = data.split(b"\n", 1)
                    if line.startswith(b"data:"):
                        item = line[5:].strip()
                        if item == b"[DONE]":
                            return
                        if item:
                            yield json.loads(item), None
            if payload["stream"]:
                if data.strip() != b"data: [DONE]":
                    raise EOFError
            else:
                yield json.loads(data), None


def finish(job, state, error=""):
    job.state, job.error, job.partial = state, error, ""
    job.duration = max(0, int((time.time() - job.started) * 1000))
    job.seq += 1


def generate(engine, owner, aid, mid, auth):
    from messaging import boundary_id, ContentRule

    def running(db):
        identify(db, owner)
        bot = owned(db, owner, aid)
        job = db.get(Generation, mid, with_for_update=True)
        card = db.get(Connector, aid)
        user = db.get(Account, owner)
        if job.state != "running":
            return None, None
        if (not available(bot) or bot.token_hash != auth or user.closed or user.disabled
                or not card or job.revision != card.revision or mid <= boundary_id(db, owner, "agent", aid)
                or db.get(PlatformSettings, 1).maintenance):
            finish(job, "failed", "授权或配置已变更，生成中断")
            db.commit()
            return None, None
        return job, card

    try:
        with Session(engine) as db:
            job, card = running(db)
            if not job:
                return
            turns, chars, seconds = db.execute(sql_text(
                "SELECT ai_turns,ai_chars,ai_seconds FROM opspolicy WHERE id=1")).one()
            endpoint = providers()[card.provider]
            bound, secret = json.loads(cipher().decrypt(card.encrypted.encode()))
            if bound != [owner, aid, endpoint]:
                raise InvalidToken
            msg = db.get(AgentMessage, mid)
            messages = [{"role": "system", "content": card.role}] if card.role else []
            if not job.isolated:
                history = db.exec(select(Generation.prompt,Generation.answer).where(
                    Generation.agent_id == aid, Generation.thread_id == job.thread_id,
                    Generation.revision == card.revision, Generation.state == "done",
                    ~Generation.isolated, Generation.answer < mid,
                    Generation.prompt > boundary_id(db, owner, "agent", aid)
                ).order_by(Generation.prompt.desc()).limit(turns)).all()
                for question, answer in reversed(history):
                    messages.append({"role":"user","content":db.get(AgentMessage,question).body})
                    messages.append({"role":"assistant","content":db.get(AgentMessage,answer).body})
            messages.append({"role":"user","content":msg.body})
            payload = dict(model=card.model, stream=card.stream, messages=messages)
        body, last = "", 0
        started = time.monotonic()
        usage = {}
        for packet, headers in packets(endpoint, secret, payload):
            if time.monotonic() - started > seconds:
                raise TimeoutError
            if packet is not None:
                if packet.get("error"):
                    raise ValueError
                if packet.get("usage"):
                    usage = packet["usage"]
                choices = packet.get("choices")
                if not choices:
                    continue
                first = choices[0]
                delta = first.get("delta") or first.get("message") or {}
                body += delta.get("content") or ""
                if len(body) > chars or secret in body:
                    raise ValueError
                if time.monotonic() - last < .15:
                    continue
                last = time.monotonic()
            with Session(engine) as db:
                job, card = running(db)
                if not job:
                    return
                if headers is not None:
                    remaining = headers.get("x-ratelimit-remaining-requests", "")
                    card.remaining = int(remaining) if remaining.isascii() and remaining.isdigit() and len(remaining) <= 9 else None
                    reset = headers.get("x-ratelimit-reset-requests", "")
                    card.reset = reset[:64] if secret not in reset else ""
                    card.updated = now()
                else:
                    normalized = unicodedata.normalize("NFKC", body).casefold()
                    if any(rule in normalized for rule in db.exec(select(ContentRule.phrase).where(ContentRule.enabled))):
                        raise ValueError
                    job.partial = body
                job.seq += 1
                db.commit()
        if not body.strip():
            raise ValueError
        with Session(engine) as db:
            job, card = running(db)
            if not job:
                return
            reply = AgentMessage(sender="agent", agent_id=aid, client_id=f"api.{mid}.{uuid4().hex}",
                                 thread_id=job.thread_id, body=body)
            db.add(reply)
            db.flush()
            job.answer = reply.id
            tokens = usage.get("total_tokens")
            if type(tokens) is int and 0 <= tokens < 2**31:
                job.tokens = tokens
            cost = usage.get("cost")
            if type(cost) in (int, float) and 0 <= cost < 1e12:
                job.cost = str(cost)
            db.get(Agent, aid).last_seen = datetime.now(UTC)
            finish(job, "done")
            db.commit()
            return
    except (httpx.TimeoutException, TimeoutError):
        error = "平台响应超时"
    except httpx.HTTPStatusError as exc:
        error = f"平台返回 HTTP {exc.response.status_code}"
    except (httpx.TransportError, EOFError):
        error = "平台连接中断"
    except (InvalidToken, KeyError):
        error = "请重新配置平台和密钥"
    except Exception:
        error = "平台回复无效、超过限制或被拦截"
    with Session(engine) as db:
        identify(db, owner)
        job = db.get(Generation, mid, with_for_update=True)
        if job and job.state == "running":
            finish(job, "failed", error)
            db.commit()


def visible(db, uid, aid, mid):
    from messaging import boundary_id
    job = db.get(Generation, mid)
    if (not job or job.owner != uid or job.agent_id != aid or
            mid <= boundary_id(db, uid, "agent", aid)):
        raise HTTPException(404, "未找到生成记录")
    return job


def snapshot(db, job):
    from operations import AgentRequest
    prompt = db.get(AgentMessage, job.prompt)
    if job.state == "waiting":
        reply = db.exec(select(AgentMessage).where(
            AgentMessage.agent_id == job.agent_id, AgentMessage.sender == "agent",
            AgentMessage.thread_id == job.thread_id, AgentMessage.id > job.prompt,
            AgentMessage.client_id == f"answer.{job.prompt}")).first()
        if reply:
            job.answer = reply.id
            finish(job, "done")
            job.duration = max(0, int((as_utc(reply.created_at)-as_utc(prompt.created_at)).total_seconds()*1000))
        elif prompt.body == "［消息已撤回］":
            finish(job, "cancelled", "已撤回")
    if job.state in ("running", "waiting") and now() - job.started > (160 if job.revision else 7200):
        finish(job, "failed", "生成超时" if job.revision else "未收到关联回复，原请求可能仍会送达")
    data = job.model_dump(exclude={"revision", "owner"})
    data["acked"] = prompt.acked
    data["received"] = prompt.acked
    if not job.revision and not prompt.acked:
        data["polled"] = db.exec(select(AgentRequest.id).where(
            AgentRequest.agent_id == job.agent_id, AgentRequest.status == 200,
            AgentRequest.route == "/api/v1/agent/inbox",
            AgentRequest.created_at >= job.started).limit(1)).first() is not None
    data["text"] = db.get(AgentMessage, job.answer).body if job.answer else job.partial
    return data


def make_router(database, current_user):
    router = APIRouter(prefix="/api/v1/connectors", tags=["connectors"])
    DB = Annotated[Session, Depends(database, scope="function")]
    Me = Annotated[Account, Depends(current_user)]

    @router.post("/batch")
    def batch(data: Batch, db: DB, me: Me):
        results = {}
        for aid in sorted(set(data.ids)):
            agent = db.exec(select(Agent).where(Agent.id == aid, Agent.owner == me.id,
                                                ~Agent.archived).with_for_update()).first()
            if not agent:
                results[aid] = "助手不可用"
                continue
            agent.paused = data.action == "pause"
            results[aid] = "已暂停" if agent.paused else "已恢复"
            db.add(ConnectorAudit(agent_id=aid, owner=me.id, action=data.action))
        db.commit()
        return results

    @router.get("/{aid}")
    def details(aid: str, db: DB, me: Me):
        bot = owned(db, me.id, aid, False)
        config = db.get(Connector, aid) or Connector(agent_id=aid, owner=me.id,
                                                    mode="poll" if bot.poll_seconds else "manual")
        data = config.model_dump(exclude={"encrypted", "owner", "revision"})
        data.update(configured=bool(config.encrypted), providers=list(providers()))
        data["history"] = db.exec(select(ConnectorAudit).where(
            ConnectorAudit.owner == me.id, ConnectorAudit.agent_id == aid)
            .order_by(ConnectorAudit.created.desc()).limit(6)).all()
        return data

    @router.post("/{aid}")
    def save(aid: str, data: Configure, db: DB, me: Me):
        bot = owned(db, me.id, aid)
        config = db.get(Connector, aid) or Connector(agent_id=aid, owner=me.id)
        if data.mode == "api":
            endpoint = providers().get(data.provider)
            if not endpoint or not data.model:
                raise HTTPException(422, "请指定已启用的平台和模型")
            if data.secret:
                key = data.secret.get_secret_value()
                if not key.isascii() or not key.isprintable() or len(key) < 8 or " " in key:
                    raise HTTPException(422, "密钥格式有误")
                config.encrypted = cipher().encrypt(json.dumps([[me.id, aid, endpoint], key]).encode()).decode()
            elif not config.encrypted or config.provider != data.provider:
                raise HTTPException(422, "首次设置或切换平台时需要提供密钥")
        else:
            config.encrypted = ""
            data.model = data.provider = ""
        bot.poll_seconds = (bot.poll_seconds or 30) if data.mode in ("poll", "local") else 0
        for k, v in data.model_dump(exclude={"secret"}).items():
            setattr(config, k, v)
        config.revision = uuid4().hex
        config.remaining, config.reset, config.updated = None, "", 0
        db.add(config)
        db.add(ConnectorAudit(agent_id=aid, owner=me.id, action=data.mode))
        db.commit()
        return details(aid, db, me)

    @router.post("/{aid}/ask")
    def ask(aid: str, data: SendMessage, background: BackgroundTasks, db: DB, me: Me):
        bot = owned(db, me.id, aid)
        existing = db.exec(select(AgentMessage).where(AgentMessage.agent_id == aid,
            AgentMessage.sender == "user", AgentMessage.client_id == data.client_id)).first()
        if existing:
            if data.body != existing.body:
                raise HTTPException(409, "请求编号冲突")
            return {"prompt": visible(db, me.id, aid, existing.id).prompt}
        msg = AgentMessage(agent_id=aid, sender="user", body=data.body, client_id=data.client_id)
        db.add(msg)
        enqueue(db, bot, msg, background, True)
        db.commit()
        return {"prompt": msg.id}

    @router.get("/{aid}/latest")
    def latest(aid: str, db: DB, me: Me, thread: str = "", prompt: int | None = None):
        from messaging import boundary_id
        owned(db, me.id, aid)
        if prompt is None:
            prompt = db.exec(select(Generation.prompt).where(
                Generation.owner == me.id, Generation.agent_id == aid, Generation.thread_id == thread,
                Generation.prompt > boundary_id(db, me.id, "agent", aid)
            ).order_by(Generation.prompt.desc()).limit(1)).first()
        if not prompt:
            return None
        data = snapshot(db, visible(db, me.id, aid, prompt))
        db.commit()
        return data

    @router.post("/{aid}/{mid}/stop")
    def stop(aid: str, mid: int, db: DB, me: Me):
        owned(db, me.id, aid)
        job = visible(db, me.id, aid, mid)
        if job.state == "running":
            finish(job, "cancelled", "已停止接收，平台可能继续计费")
        elif job.state == "waiting":
            raise HTTPException(409, "轮询助手不支持停止")
        data = snapshot(db, job)
        db.commit()
        return data

    @router.post("/{aid}/{mid}/again")
    def again(aid: str, mid: int, background: BackgroundTasks, db: DB, me: Me):
        bot = owned(db, me.id, aid)
        job = visible(db, me.id, aid, mid)
        card = db.get(Connector, aid)
        if job.state in ("running", "waiting") or not card or card.revision != job.revision:
            raise HTTPException(409, "生成尚未结束或连接配置已变化")
        msg = AgentMessage(agent_id=aid, sender="user", thread_id=job.thread_id,
                           body=db.get(AgentMessage, job.prompt).body, client_id=uuid4().hex)
        db.add(msg)
        enqueue(db, bot, msg, background, job.isolated)
        db.commit()
        return {"prompt": msg.id}

    return router
