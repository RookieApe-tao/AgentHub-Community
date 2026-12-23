"""Private notes, versioned prompts and explicitly shared, live source references."""
import json
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field as Param
from sqlalchemy import Column, JSON
from sqlmodel import SQLModel, Field, Session, select

from agents import Agent
from extract import extract
from isolation import identify
from messaging import ChatFile, MessageFavorite, download, visible
from models import Account
from work import Task


class Resource(SQLModel, table=True):
    id: str = Field(default_factory=lambda:uuid4().hex, primary_key=True)
    owner: str = Field(index=True)
    kind: str
    title: str
    tags: str
    body: str
    source: str
    version: int = 1
    agents: list = Field(sa_column=Column(JSON, nullable=False))
    history: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class Entry(BaseModel):
    kind: Literal["note","prompt","knowledge"]
    title: str = Param(min_length=1,max_length=100)
    tags: str = Param(default="",max_length=200)
    body: str = Param(default="",max_length=50000)
    source: str = Param(default="",max_length=200)
    agents: list[str] = Param(default_factory=list,max_length=100)
    version: int = 0


def content(db, row):
    if row.source.startswith("file:"):
        fid = row.source[5:]
        download(db,fid,row.owner)
        return extract(db.get(ChatFile,fid))
    return row.body


def make_router(database,current_user,authenticate):
    router = APIRouter(prefix="/api/v1")
    DB = Annotated[Session,Depends(database,scope="function")]
    Me = Annotated[Account,Depends(current_user)]
    Bot = Annotated[Agent,Depends(authenticate)]

    def owned(db,uid,rid):
        row=db.get(Resource,rid,with_for_update=True)
        if not row or row.owner!=uid:
            raise HTTPException(404,"资料不存在")
        return row

    @router.post("/library")
    @router.post("/library/{rid}/save")
    def save(data:Entry,db:DB,me:Me,rid:str=""):
        if not data.title.strip() or (data.agents and data.kind=="note"):
            raise HTTPException(422,"请检查标题和分享范围")
        for aid in data.agents:
            a=db.get(Agent,aid)
            if not a or a.owner!=me.id or a.archived:
                raise HTTPException(403,"仅可授权自己的可用助手")
        row=owned(db,me.id,rid) if rid else Resource(owner=me.id,kind=data.kind)
        if rid:
            if data.version!=row.version or row.kind!=data.kind:
                raise HTTPException(409,"版本已更新，请刷新")
            if row.kind=="prompt":
                row.history=[*row.history,dict(version=row.version,title=row.title,body=row.body,tags=row.tags)]
            row.version+=1
        if data.source:
            if data.kind=="knowledge" and data.source.startswith("file:"):
                data.body=""
            elif data.kind=="note" and rid and row.source==data.source:
                pass
            elif data.kind=="note" and data.source.startswith("task:"):
                task=db.get(Task,data.source[5:])
                if not task or task.owner!=me.id or not task.plan.get("archived"):
                    raise HTTPException(404,"找不到归档任务")
                data.body=task.body+"\n"+json.dumps([e.get("result") or e.get("message") for e in task.history],ensure_ascii=False)[:45000]
            elif data.kind=="note" and data.source.startswith("star:"):
                mark=data.source.split(":")
                if len(mark)!=4 or not mark[3].isascii() or not mark[3].isdigit() or len(mark[3])>9:
                    raise HTTPException(422,"收藏编号错误")
                _,kind,peer,mid=mark
                if not db.get(MessageFavorite,(me.id,kind,peer,int(mid))):
                    raise HTTPException(404,"收藏不存在")
                data.body=visible(db,me.id,kind,peer,int(mid)).body
            else:
                raise HTTPException(422,"不支持该来源")
        for key,value in data.model_dump(exclude={"version"}).items():
            setattr(row,key,value)
        if not content(db,row).strip():
            raise HTTPException(422,"没有可用内容")
        db.add(row)
        db.commit()
        return row

    @router.post("/library/{rid}/delete")
    def remove(rid:str,db:DB,me:Me):
        db.delete(owned(db,me.id,rid))
        db.commit()
        return {"ok":True}

    def search(db,uid,q,agent=None):
        result=[]
        for row in db.exec(select(Resource).where(Resource.owner==uid).order_by(Resource.title)):
            if agent and (agent not in row.agents or row.kind=="note"):
                continue
            try:
                body=content(db,row)
            except HTTPException:
                if not agent:
                    result.append(dict(id=row.id,title=row.title,kind=row.kind,unavailable=True))
                continue
            pos=body.casefold().find(q.casefold())
            if pos<0 and q.casefold() not in (row.title+" "+row.tags).casefold():
                continue
            if agent:
                start=max(0,pos-120)
                result.append(dict(id=row.id,title=row.title,version=row.version,offset=start,
                                   excerpt=body[start:start+2000],citation=f"[资料:{row.id}@{row.version}]"))
                if len(result)>=20:
                    break
            else:
                result.append(dict(row.model_dump(),body=body))
        return result

    @router.get("/library")
    def listing(db:DB,me:Me,q:str=""):
        return search(db,me.id,q)

    @router.get("/agent/library", summary="按关键词查询已授权资料，返回摘录数组；引用时保留 citation，不跨会话泄露。")
    def retrieve(db:DB,agent:Bot,q:str=""):
        # Owner's current visibility is authoritative even for group attachments.
        # Never expose the owner's unfiltered list, grant metadata or past versions.
        identify(db,agent.owner)
        try:
            return search(db,agent.owner,q,agent.id)
        finally:
            identify(db,agent.owner,agent.id)

    return router
