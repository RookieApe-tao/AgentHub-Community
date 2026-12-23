from sqlalchemy import text
from test_api import clients, register
from test_groups import setup_room
from test_messaging import upload
import main


def test_state_and_recall(clients):
    a,b,c = clients
    room,aid,*_ = setup_room(clients)
    register(c,"clark")
    root = "conversations/friend/"
    msg = a.post("messages/bob",json=dict(body="quote",client_id="test")).json()
    req = dict(message_id=msg["id"])
    assert b.post(root+"alice/recall",json=req).status_code==403
    assert c.post(root+"alice/recall",json=req).status_code==403
    assert b.post(root+"alice",json=dict(pinned=True,action="read")).is_success
    assert b.get("conversations").json()[0]["pinned"]
    assert not b.get("conversations").json()[0]["unread"]
    b.post(root+"alice",json=dict(action="unread"))
    assert b.get("conversations").json()[0]["marked"]
    assert b.post(root+"alice",json=dict(action="hide")).is_success
    assert b.get("conversations").json()[0]["hidden"]
    assert a.post(root+"bob/recall",json=req).is_success
    assert b.get("messages/alice").json()[0]["body"]=="［消息已撤回］"
    a.post("messages/bob",json=dict(body="again",client_id="again"))
    assert not b.get("conversations").json()[0]["hidden"]
    assert b.post(root+"alice",json=dict(action="clear")).is_success
    assert not b.get("messages/alice").json()
    assert len(a.get("messages/bob").json())==2
    assert b.post(root+"alice/favorite",json=dict(**req,saved=True)).status_code==404
    msg=a.post("agents/"+aid+"/messages",json=dict(body="hello",client_id="1")).json()
    assert a.post("conversations/agent/"+aid+"/recall",json={"message_id":msg["id"]}).is_success
    a.post("conversations/agent/"+aid,json={"action":"clear"})
    assert a.get("agents/"+aid+"/messages").json()==[]


def test_file_forward_and_rate(clients):
    a,b,c=clients
    room,aid,*_=setup_room(clients)
    root="conversations/friend/bob"
    with main.engine.begin() as db:
        db.execute(text("UPDATE opspolicy SET upload_rate=1"))
    file=a.post(root+"/files",json=upload()).json()
    assert a.post(root+"/files",json=upload()).json()==file
    assert a.post(root+"/files",json=upload("two")).status_code==429
    req=dict(message_id=file["message_id"])
    forward=dict(**req,kind="group",peer=room.split("/")[1],client_id="1")
    assert b.post("conversations/friend/alice/forward",json=forward).status_code==403
    b.post(room+"/accept")
    out=b.post("conversations/friend/alice/forward",json=forward).json()
    assert out["id"]!=file["id"]
    assert a.post(root+"/recall",json=req).is_success
    assert b.get("files/"+file["id"]).status_code==404
    assert a.get("files/"+out["id"]).content==b"abc"
    assert b.post("conversations/group/"+forward["peer"],json={"action":"clear"}).is_success
    assert not b.get(room).json()["messages"]
    assert len(a.get(room).json()["messages"])==1
