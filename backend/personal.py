"""Personal storage and login activity. Never load file bytes for listings."""
import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import update

import account_security as security
from agents import Agent
from groups import Room
from messaging import ContentReport
from models import Credentials, LoginSession
from security import get_password_hash, verify_password
from social import Portrait
from work import Task

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, text
from sqlmodel import Session, select

from messaging import ChatFile
from models import Account


class Feedback(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


def router(database, current_user, cookie):
    api = APIRouter(prefix="/api/v1/personal")
    DB = Annotated[Session, Depends(database, scope="function")]
    Me = Annotated[Account, Depends(current_user)]

    @api.get("/history")
    def history(user: Me, db: DB):
        source = "my_login_history" if db.get_bind().dialect.name == "postgresql" else "loginevent"
        rows = db.execute(text(f"""SELECT occurred_at, success FROM {source}
            WHERE account_id=:uid AND method='password' ORDER BY id DESC LIMIT 30"""), {"uid": user.id})
        return [dict(r) for r in rows.mappings()]

    @api.get("/files")
    def files(user: Me, db: DB, q: str = Query("", max_length=120), page: int = Query(1, ge=1, le=1000000)):
        cap = db.scalar(text("""SELECT coalesce(quota_mib,
            (SELECT default_quota_mib FROM platformsettings WHERE id=1)) FROM account WHERE id=:uid"""),
            {"uid": user.id})
        mine = ChatFile.owner == user.id
        size = func.length(ChatFile.content)
        used = db.scalar(select(func.sum(size)).where(mine)) or 0
        rows = db.exec(select(ChatFile.id, ChatFile.name, ChatFile.uploaded, size.label("size"))
            .where(mine, ChatFile.name.contains(q.strip(), autoescape=True))
            .order_by(ChatFile.uploaded.desc(), ChatFile.id).offset((page-1)*20).limit(21)).all()
        return dict(used=used, quota=None if cap in (None, -1) else cap*1048576,
                    more=len(rows)>20, items=[dict(r._mapping) for r in rows[:20]])

    @api.post("/files/{fid}/delete")
    def remove(fid: str, user: Me, db: DB):
        result = db.execute(delete(ChatFile).where(ChatFile.id == fid, ChatFile.owner == user.id))
        if not result.rowcount:
            raise HTTPException(404, "附件不存在")
        db.commit()
        return {"ok": True}

    @api.post("/feedback")
    def feedback(data: Feedback, user: Me, db: DB, request: Request):
        security.limits.check(request, "feedback", request.state.login_limit, user.id)
        if not data.body.strip():
            raise HTTPException(422, "请填写反馈内容")
        db.add(ContentReport(owner=user.id, kind="feedback", peer=user.id,
            author="user:"+user.id, message_id=secrets.randbelow(2147483647),
            reason="意见反馈", body=data.body.strip(), created_at=datetime.now(UTC)))
        db.commit()
        return {"ok": True}

    @api.post("/close")
    def close(data: Credentials, user: Me, db: DB, request: Request, response: Response):
        security.limits.check(request, "close", request.state.login_limit, user.id)
        account = db.get(Account, user.id, with_for_update=True, populate_existing=True)
        if data.id != user.id or not verify_password(data.password, account.password_hash):
            raise HTTPException(400, "账号或密码不正确")
        if any(user.id in room.users for room in db.exec(select(Room).where(Room.owner == user.id))):
            raise HTTPException(409, "请先转让或解散你管理的群聊")
        if db.exec(select(Task.id).where(Task.owner == user.id,
                   Task.status.not_in(["done", "failed", "cancelled"]))).first():
            raise HTTPException(409, "请先结束未完成的任务")
        # Retain the handle for referential integrity. No reusable credentials remain.
        account.closed = True
        account.password_hash = get_password_hash(secrets.token_urlsafe(48))
        account.name, account.signature, account.allow_requests = "已注销用户", "", False
        db.execute(update(Agent).where(Agent.owner == user.id).values(
            token_hash=None, paused=True, archived=True))
        db.execute(update(Task).where(Task.owner == user.id).values(wake_at=None))
        for model in (security.RecoveryCode, security.PushSubscription, LoginSession, ChatFile):
            db.execute(delete(model).where(model.owner == user.id))
        db.execute(delete(Portrait).where(Portrait.kind == "user", Portrait.target == user.id))
        db.commit()
        response.delete_cookie(cookie, path="/api/v1")
        return {"ok": True}

    return api
