"""Session-bound chat cursors and compare-and-swap storage for device changes."""
import asyncio
import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field as Param
from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel, Session, Field, select
from starlette.concurrency import run_in_threadpool

from messaging import access, latest_id, boundary_id, ConversationState
from models import Account


class DeviceValue(SQLModel, table=True):
    owner: str = Field(primary_key=True)
    key: str = Field(primary_key=True)
    value: str
    version: int


class Change(BaseModel):
    value: str = Param(max_length=50000)
    version: int = Param(ge=0)


def make_router(database,current_user):
    router=APIRouter(prefix="/api/v1")
    DB=Annotated[Session,Depends(database,scope="function")]
    Me=Annotated[Account,Depends(current_user)]

    @router.get("/sync/{key}")
    def read(key:str,db:DB,me:Me):
        return db.get(DeviceValue,(me.id,key)) or dict(version=0,value="")

    @router.post("/sync/{key}")
    def change(key:str,data:Change,db:DB,me:Me):
        if key not in ("prefs","replies"):
            parts=key.split(":")
            if len(parts)!=4 or parts[0]!="draft" or len(key)>150 or len(data.value)>4000:
                raise HTTPException(422,"无效的草稿")
            _,kind,peer,thread=parts
            access(db,me.id,kind,peer)
            if thread:
                from agents import require_thread
                require_thread(db,peer if kind=="agent" else "",thread)
        row=db.get(DeviceValue,(me.id,key),with_for_update=True)
        if not row:
            row=DeviceValue(owner=me.id,key=key,version=0)
        if data.version!=row.version:
            raise HTTPException(409,"另一台设备已修改")
        row.version+=1
        row.value=data.value
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409,"另一台设备已修改")
        return row

    # No long-held session or transaction. A cursor is only a hint. The normal
    # history endpoint rechecks visibility and supplies the ordered snapshot.
    @router.websocket("/live/{kind}/{peer}")
    async def stream(ws:WebSocket,kind:str,peer:str):
        scheme="https" if os.getenv("COOKIE_SECURE")=="1" or ws.url.scheme=="wss" else "http"
        if ws.headers.get("origin")!=scheme+"://"+ws.headers.get("host","") or kind not in {"friend","group","agent"}:
            return await ws.close(1008)

        def cursor():
            session=database(ws)
            try:
                db=next(session)
                user=current_user(ws,db)
                access(db,user.id,kind,peer)
                state=db.get(ConversationState,(user.id,kind,peer))
                return [user.id,latest_id(db,user.id,kind,peer),boundary_id(db,user.id,kind,peer),
                        state.read_id if state else 0]
            finally:
                session.close()

        previous=None
        seq=0
        try:
            while True:
                value=await run_in_threadpool(cursor)
                if previous is None:
                    await ws.accept()
                if previous!=value or seq%10==0:
                    await ws.send_json(dict(seq=seq,owner=value[0],latest=value[1],cleared=value[2],read=value[3]))
                    previous=value
                seq+=1
                try:
                    await asyncio.wait_for(ws.receive_text(),timeout=1)
                    return await ws.close(1008)
                except asyncio.TimeoutError:
                    pass
        except HTTPException:
            await ws.close(1008)
        except WebSocketDisconnect:
            return

    return router
