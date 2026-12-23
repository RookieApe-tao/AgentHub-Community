from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from starlette.websockets import WebSocketDisconnect
from test_api import clients
from test_groups import setup_room
from test_messaging import upload
from extract import office


def test_thread_identity(clients):
    a,b,bot=clients
    _,x,y,ha,hb=setup_room(clients)
    path="agents/"+x
    tid=a.post(path+"/threads",json={"name":"市场"}).json()["id"]
    assert b.get(path+"/threads").status_code==404
    assert a.post(path+"/threads/"+tid,json={"name":"调研"}).json()["name"]=="调研"
    msg=dict(thread_id=tid,client_id="one",body="独立问题")
    assert a.post(path+"/messages",json=msg).is_success
    assert a.post(path+"/messages",json={**msg,"thread_id":""}).status_code==409
    assert bot.get("agent/inbox",headers=ha).json()["items"][0]["thread_id"]==tid
    assert bot.post("agent/messages",headers=hb,json=msg).status_code==404
    assert bot.post("agent/messages",headers=ha,json=msg).json()["thread_id"]==tid


def test_live_knowledge_and_revocation(clients):
    a,b,bot=clients
    room,x,y,ha,hb=setup_room(clients)
    b.post(room+"/accept")
    file=a.post("conversations/group/"+room.split("/")[1]+"/files",json=upload()).json()
    assert b.get("files/"+file["id"]+"/text").json()=={"text":"abc"}
    entry=dict(kind="knowledge",source="file:"+file["id"],title="参考")
    rid=b.post("library",json=entry).json()["id"]
    path="library/"+rid
    assert bot.get("agent/library",headers=hb).json()==[]
    assert a.post(path+"/delete").status_code==404
    assert b.post(path+"/save",json=dict(entry,version=1,agents=[x])).status_code==403
    assert b.post(path+"/save",json=dict(entry,version=1,agents=[y])).is_success
    assert bot.get("agent/library?q=abc",headers=hb).json()[0]["excerpt"]=="abc"
    assert not bot.get("agent/library",headers=ha).json()
    assert b.post(path+"/save",json=dict(entry,version=2)).is_success
    assert not bot.get("agent/library",headers=hb).json()
    assert b.post(path+"/save",json=dict(entry,version=3,agents=[y])).is_success
    b.post(room+"/leave")
    assert not bot.get("agent/library",headers=hb).json()
    assert b.get("library").json()[0]["unavailable"]
    assert b.get("files/"+file["id"]+"/text").status_code==403
    assert b.post(path+"/delete").is_success


def test_prompt_versions_and_notes(clients):
    a,b,_=clients
    setup_room(clients)
    form=dict(kind="prompt",title="测试",body="{{主题}}")
    row=a.post("library",json=form).json()
    path="library/"+row["id"]+"/save"
    assert a.post(path,json=dict(form,body="改版",version=1)).json()["history"][0]["body"]==form["body"]
    assert a.post(path,json=form).status_code==409
    assert b.get("library").json()==[]
    m=a.post("messages/bob",json=dict(client_id="1",body="资料")).json()
    form=dict(kind="note",title="笔记",source="star:friend:bob:"+str(m["id"]))
    assert a.post("library",json=form).status_code==404
    a.post("conversations/friend/bob/favorite",json=dict(message_id=m["id"],saved=True))
    assert a.post("library",json=form).json()["body"]=="资料"


def test_device_conflicts_and_socket_origin(clients):
    a,b,_=clients
    setup_room(clients)
    path="sync/draft:friend:bob:"
    change=dict(version=0,value="draft")
    assert a.post(path,json=change).json()["version"]==1
    assert a.post(path,json=change).status_code==409
    assert b.get(path).json()["value"]==""
    assert b.post(path,json=change,headers={"x-workspace":"alice"}).status_code==401
    url="wss://testserver/api/v1/live/friend/bob"
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect(url,headers={"origin":"https://other"}):
            pass
    with a.websocket_connect(url,headers={"origin":"https://testserver"}) as ws:
        assert ws.receive_json()["owner"]=="alice"
        m=b.post("messages/alice",json={"body":"消息","client_id":"one"}).json()
        assert ws.receive_json()["latest"]==m["id"]


def test_office():
    def package(**parts):
        buf=BytesIO()
        with ZipFile(buf,"w") as z:
            z.writestr("[Content_Types].xml","<Types/>")
            for path,value in parts.items():
                z.writestr(path,value)
        return buf.getvalue()
    assert office(package(**{"word/document.xml":"<doc><body><p><t>标题</t></p></body></doc>"}),"docx")=="标题"
    sheet=package(**{"xl/workbook.xml":"<workbook/>","xl/sharedStrings.xml":"<sst><si><t>日期</t></si></sst>",
                    "xl/worksheets/sheet1.xml":'<sheet><row><c t="s"><v>0</v></c><c><v>35</v></c></row></sheet>'})
    assert "日期\t35" in office(sheet,"xlsx")
    with pytest.raises(HTTPException):
        office(package(**{"word/document.xml":"<!DOCTYPE doc><doc/>"}),"docx")


def test_global_search_boundaries(clients):
    a,b,bot=clients
    room,x,y,ha,hb=setup_room(clients)
    msg=dict(body="共有关键字",client_id="q")
    a.post("agents/"+x+"/messages",json=msg)
    a.post(room+"/messages",json=dict(msg,agent_ids=[]))
    b.post(room+"/accept")
    a.post("messages/bob",json=msg)
    def find(c):
        return sorted(m["kind"] for m in c.post("history-search",json={"query":"关键"}).json())
    assert find(a)==["agent","friend","group"]
    assert find(b)==["friend"]
    b.post("conversations/friend/alice",json={"action":"hide"})
    assert not find(b)
    b.post("conversations/friend/alice",json={"action":"clear"})
    b.post("conversations/friend/alice",json={"action":"show"})
    assert not find(b)


def test_forward_to_default_and_thread_read_isolation(clients):
    a,b,bot=clients
    _,x,_,ha,_=setup_room(clients)
    path="conversations/agent/"+x
    tid=a.post("agents/"+x+"/threads",json=dict(name="评审")).json()["id"]
    m=b.post("messages/alice",json=dict(body="转发",client_id="post")).json()
    assert a.post("conversations/friend/bob/forward",json=dict(
        message_id=m["id"],kind="agent",peer=x,client_id="test")).is_success
    for i,t in enumerate([tid,""]):
        reply=bot.post("agent/messages",headers=ha,json=dict(thread_id=t,body="回复",client_id=str(i))).json()
    assert a.post(path,json=dict(read_id=reply["id"])).is_success
    def state():
        return next(row for row in a.get("conversations").json() if row["peer"]==x)
    assert state()["unread"]==state()["threads"][tid]["unread"]==1
    assert a.post(path,json=dict(action="read")).is_success
    assert state()["unread"]==0
