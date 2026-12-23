from base64 import b64encode
from test_api import clients, register
from test_groups import setup_room


def test_contact_prefs_and_receipts(clients):
    a,b,c=clients
    room,x,y,*_=setup_room(clients)
    register(c,"clark")
    assert a.post("contacts/bob",json=dict(action="remark",remark="客户")).is_success
    assert a.get("contacts").json()[0]["remark"]=="客户"
    assert b.get("contacts").json()==[]
    assert c.post("contacts/bob",json=dict(action="remark",remark="test")).status_code==403
    message=a.post("messages/bob",json={"body":"hi","client_id":"1"}).json()
    path="conversations/friend/bob/receipts"
    assert a.get(path).json()["readers"][0]["read"]==0
    assert c.get(path).status_code==403
    b.post("conversations/friend/alice",json={"read_id":message["id"]})
    assert a.get(path).json()["readers"][0]["read"]==message["id"]
    assert a.post("contacts/bob",json={"action":"block"}).is_success
    assert b.get("friends").json()==[]
    assert b.get("messages/alice").status_code==403
    assert a.post("friends/bob",json={"action":"request"}).status_code==403
    assert b.post("friends/alice",json={"action":"request"}).status_code==403
    assert b.post("contacts/alice",json={"action":"unblock"}).is_success
    assert b.post("friends/alice",json={"action":"request"}).status_code==403
    assert a.post("contacts/bob",json={"action":"unblock"}).is_success
    assert b.post("friends/alice",json={"action":"request"}).is_success
    assert a.post("friends/bob",json={"action":"accept"}).is_success
    assert a.post("contacts/bob",json={"action":"remove"}).is_success
    assert b.get("friends").json()==[]


def test_group_admin_and_pictures(clients):
    a,b,c=clients
    room,x,y,*_=setup_room(clients)
    register(c,"clark")
    path="portraits/group/"+room.split("/")[1]
    img={"rgba":b64encode(bytes([10,80,64,255])*96*96).decode()}
    assert a.post(path,json={"rgba":"wrong"}).status_code==422
    assert a.post(path,json=img).is_success
    assert b.get(path).status_code==404
    assert a.post(room+"/transfer",json={"user_id":"bob"}).status_code==409
    b.post(room+"/accept")
    assert b.get(path).content.startswith(b"\x89PNG")
    assert b.post(path,json=img).status_code==403
    assert b.post("portraits/agent/"+x,json=img).status_code==403
    assert a.post("portraits/user/bob",json=img).status_code==403
    assert a.post(room+"/bulletin",json={"body":"欢迎"}).is_success
    assert b.get(room).json()["bulletin"]=="欢迎"
    assert b.post(room+"/remove",json={"user_id":"alice"}).status_code==403
    assert a.post(room+"/remove",json={"user_id":"bob"}).is_success
    assert b.get(path).status_code==404
    a.post(room+"/members",json={"user_ids":["bob"]})
    b.post(room+"/accept")
    assert b.get(room).json()["messages"]==[]
    assert a.post(room+"/transfer",json={"user_id":"bob"}).is_success
    assert a.post(room+"/bulletin",json={"body":"again"}).status_code==403
    assert b.post(path,json={"rgba":""}).is_success
    assert b.post(room+"/dissolve",json={"confirm_name":"bad"}).status_code==422
    assert b.post(room+"/dissolve",json={"confirm_name":"项目"}).is_success
    assert a.get("groups").json()==b.get("groups").json()==[]
    assert a.get(room).status_code in (403,404)
