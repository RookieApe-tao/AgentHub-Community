"""Contact management and authenticated profile images."""
import base64
import struct
import zlib
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field as Input
from sqlalchemy import text
from sqlmodel import SQLModel, Field, Session, select

from agents import Agent, AgentMessage
from groups import Room, member, writable
from messaging import ConversationState, access, Kind
from models import Account, Friendship, Handle


class ContactPref(SQLModel,table=True):
    owner: str = Field(primary_key=True,foreign_key="account.id")
    peer: str = Field(primary_key=True,foreign_key="account.id")
    remark: str = ""
    blocked: bool = False


class Portrait(SQLModel,table=True):
    kind: str = Field(primary_key=True)
    target: str = Field(primary_key=True)
    version: str
    png: bytes


class ContactEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["remark","remove","block","unblock"]
    remark: str = Input(default="",max_length=40)


def lock_pair(db,owner,peer):
    pair = tuple(sorted((owner,peer)))
    db.exec(select(Account.id).where(Account.id.in_(pair)).order_by(Account.id).with_for_update()).all()
    return pair


def blocked(db,owner,peer):
    if db.get_bind().dialect.name=="postgresql":
        return db.execute(text("SELECT hub_blocked(:peer)"),{"peer":peer}).scalar_one()
    return any(p and p.blocked for p in (db.get(ContactPref,(owner,peer)),db.get(ContactPref,(peer,owner))))


def available(db,uid):
    keys={("user",uid)}
    for f in db.exec(select(Friendship).where(Friendship.accepted,
                   (Friendship.first==uid)|(Friendship.second==uid))):
        keys.add(("user",f.second if f.first==uid else f.first))
    keys.update(("agent",aid) for aid in db.exec(select(Agent.id).where(Agent.owner==uid,~Agent.archived)))
    for room in db.exec(select(Room)):
        if room.users.get(uid) is not None:
            keys.add(("group",room.id))
            keys.update(("user",u) for u,v in room.users.items() if v is not None)
            keys.update(("agent",a) for a in room.agents)
    return keys


class Image(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rgba: str = Input(max_length=49152)


def encode(value):
    try:
        pixels=base64.b64decode(value,validate=True)
    except ValueError:
        raise HTTPException(422,"头像格式错误")
    if len(pixels)!=96*96*4:
        raise HTTPException(422,"头像尺寸错误")

    def chunk(kind,data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))

    rows=b"".join(b"\0"+pixels[i:i+384] for i in range(0,len(pixels),384))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",96,96,8,6,0,0,0))+
            chunk(b"IDAT",zlib.compress(rows))+chunk(b"IEND",b""))


PictureKind=Literal["user","agent","group"]


def make_router(database,current_user):
    router=APIRouter(prefix="/api/v1")
    DB=Annotated[Session,Depends(database,scope="function")]
    Me=Annotated[Account,Depends(current_user)]

    @router.get("/contacts")
    def contacts(db:DB,me:Me):
        return [dict(peer=p.peer,blocked=p.blocked,remark=p.remark)
                for p in db.exec(select(ContactPref).where(ContactPref.owner==me.id))]

    @router.post("/contacts/{peer}")
    def update(peer:Handle,data:ContactEdit,db:DB,me:Me):
        if peer==me.id or not db.get(Account,peer):
            raise HTTPException(404,"账号不存在")
        pair=lock_pair(db,me.id,peer)
        link=db.get(Friendship,pair,with_for_update=True)
        pref=db.get(ContactPref,(me.id,peer)) or ContactPref(owner=me.id,peer=peer)
        if data.action in ("remark","remove") and (not link or not link.accepted):
            raise HTTPException(403,"仅可管理自己的好友")
        if data.action=="remark":
            pref.remark=data.remark.strip()
            if not pref.remark.isprintable():
                raise HTTPException(422,"备注包含无效字符")
        elif data.action=="unblock":
            pref.blocked=False
        else:
            if link:
                db.delete(link)
            pref.remark=""
            if data.action=="block":
                pref.blocked=True
        db.add(pref)
        db.commit()
        return {"ok":True}

    @router.get("/portraits")
    def versions(db:DB,me:Me):
        allowed=available(db,me.id) if db.get_bind().dialect.name!="postgresql" else None
        return {k+":"+p:v for k,p,v in db.exec(select(Portrait.kind,Portrait.target,Portrait.version))
                if allowed is None or (k,p) in allowed}

    @router.get("/portraits/{kind}/{target}")
    def image(kind:PictureKind,target:str,db:DB,me:Me):
        if db.get_bind().dialect.name!="postgresql" and (kind,target) not in available(db,me.id):
            raise HTTPException(404,"头像不可用")
        row=db.get(Portrait,(kind,target))
        if not row:
            raise HTTPException(404,"头像不存在")
        return Response(row.png,media_type="image/png",headers={"Cache-Control":"private, no-store",
                        "X-Content-Type-Options":"nosniff"})

    @router.post("/portraits/{kind}/{target}")
    def change(kind:PictureKind,target:str,data:Image,db:DB,me:Me):
        if kind=="group":
            obj=member(db,target,me.id)
            writable(obj)
            owner=obj.owner
        elif kind=="agent":
            obj=access(db,me.id,kind,target)
            owner=obj.owner if not obj.archived else None
        else:
            db.get(Account,me.id,with_for_update=True)
            owner=target
        if owner!=me.id:
            raise HTTPException(403,"没有修改头像的权限")
        row=db.get(Portrait,(kind,target),with_for_update=True)
        if data.rgba:
            row=row or Portrait(kind=kind,target=target)
            row.version=uuid4().hex
            row.png=encode(data.rgba)
            db.add(row)
        elif row:
            db.delete(row)
        db.commit()
        return {"ok":True}

    @router.get("/conversations/{kind}/{peer}/receipts")
    def receipts(kind:Kind,peer:str,db:DB,me:Me):
        obj=access(db,me.id,kind,peer)
        if kind=="agent":
            return {"acked":list(db.exec(select(AgentMessage.id).where(AgentMessage.agent_id==peer,
                AgentMessage.sender=="user",AgentMessage.acked)))}
        members={peer:0} if kind=="friend" else {
            u:since for u,since in obj.users.items() if u!=me.id and since is not None}
        if db.get_bind().dialect.name=="postgresql":
            positions=dict(db.execute(text("SELECT * FROM hub_readers(:k,:p)"),dict(k=kind,p=peer)).all())
        else:
            positions={u:r for u,r in db.exec(select(ConversationState.owner,ConversationState.read_id).where(
                ConversationState.kind==kind,ConversationState.peer==(me.id if kind=="friend" else peer),
                ConversationState.owner.in_(members)))}
        return {"readers":[dict(since=since,read=positions.get(u,0)) for u,since in members.items()]}

    return router
