from base64 import b64encode
from test_groups import setup_room
from test_api import clients, register  # noqa: F401


def upload(key="one"):
    return {"client_id":key,"name":"记录.txt","content":b64encode(b"abc").decode()}


def test_chat_read_positions_and_files(clients):
    a,b,c=clients
    setup_room(clients)
    register(c,"clark")
    url="conversations/friend/bob/files"
    first=a.post(url,json=upload()).json()
    assert a.post(url,json=upload()).json()==first
    assert a.post(url,json={**upload(),"name":"new.txt"}).status_code==409
    assert a.post(url,json={**upload(),"name":"bad.exe"}).status_code==400
    assert a.post(url,json={**upload(),"name":"bad.pdf"}).status_code==400
    assert a.post(url,json={**upload(),"content":"A"*700000}).status_code==413
    assert c.post(url,json=upload()).status_code==403
    file="files/"+first["id"]
    assert b.get(file).content==b"abc"
    assert c.get(file).status_code==403
    assert a.get(file).headers["content-disposition"].startswith("attachment;")
    msg=a.post("messages/bob",json={"body":"hello","client_id":"2"}).json()
    assert b.get("conversations").json()[0]["unread"]==2
    url="conversations/friend/alice"
    assert b.post(url,json={"read_id":msg["id"],"muted":True}).is_success
    assert b.post(url,json={"read_id":first["message_id"]}).is_success
    assert b.post(url,json={"read_id":99999}).status_code==404
    assert c.post("login",json={"id":"bob","password":"private-passphrase"}).is_success
    state=c.get("conversations").json()[0]
    assert state["muted"] and state["unread"]==0 and state["read_id"]==msg["id"]
    fav={"message_id":msg["id"],"saved":True}
    assert b.post(url+"/favorite",json=fav).is_success
    assert c.get("favorites").json()[0]["body"]=="hello"
    assert not a.get("favorites").json()
    assert c.post(url+"/favorite",json={**fav,"saved":False}).is_success
    assert not b.get("favorites").json()


def test_group_visibility_and_agent_files(clients):
    a,b,bot=clients
    room,x,y,ha,hb=setup_room(clients)
    url="conversations/group/"+room.split("/")[1]
    original=a.post(url+"/files",json=upload()).json()
    assert b.get("files/"+original["id"]).status_code==403
    assert b.post(room+"/accept").is_success
    assert b.get("files/"+original["id"]).status_code==404
    added=a.post(url+"/files",json=upload("two")).json()
    assert b.get("files/"+added["id"]).content==b"abc"
    assert b.get("conversations").json()[0]["unread"]==1
    assert b.post(url+"/favorite",json={"message_id":added["message_id"],"saved":True}).is_success
    assert b.post(room+"/leave").is_success
    assert b.get("files/"+added["id"]).status_code==403
    assert not b.get("favorites").json()
    f=a.post("conversations/agent/"+x+"/files",json=upload("3")).json()
    assert bot.get("agent/files/"+f["id"],headers=ha).content==b"abc"
    assert bot.get("agent/files/"+f["id"],headers=hb).status_code==404
    reply=bot.post("agent/files",headers=hb,json=upload()).json()
    assert b.get("files/"+reply["id"]).content==b"abc"
    assert a.get("files/"+reply["id"]).status_code==403


def test_shared_quota_and_retry(clients):
    import main
    from sqlalchemy import text
    a, b, bot = clients
    _, x, _, ha, hb = setup_room(clients)
    url = "conversations/agent/" + x + "/files"
    first = a.post(url, json=upload()).json()
    with main.engine.begin() as db:
        db.execute(text("UPDATE account SET quota_mib=0 WHERE id='alice'"))
    assert a.post(url, json=upload()).json() == first
    assert a.get("files/" + first["id"]).content == b"abc"
    assert a.post(url, json=upload("two")).status_code == 413
    assert bot.post("agent/files", headers=ha, json=upload()).status_code == 413
    assert bot.post("agent/files", headers=hb, json=upload()).is_success


def test_platform_limits_and_exemption(clients):
    import main
    from sqlalchemy import text
    a, b, bot = clients
    _, x, _, ha, _ = setup_room(clients)
    url = "conversations/agent/" + x + "/files"
    with main.engine.begin() as db:
        db.execute(text("UPDATE platformsettings SET default_quota_mib=0, upload_kib=1"))
    assert a.get("upload-limit").json() == {"upload_kib": 1}
    assert a.post(url, json=upload()).status_code == 413
    with main.engine.begin() as db:
        db.execute(text("UPDATE account SET quota_mib=-1 WHERE id='alice'"))
    assert a.post(url, json=upload()).is_success
    oversized = dict(upload("large"), content=b64encode(b"a" * 1025).decode())
    assert bot.post("agent/files", headers=ha, json=oversized).status_code == 413
    assert a.post(url, json=oversized).status_code == 413


def test_report_visibility_and_rules(clients):
    import main
    from sqlmodel import Session, select
    from messaging import ContentReport, ContentRule
    a, b, c = clients
    room, x, _, ha, _ = setup_room(clients)
    register(c, "clark")
    msg = a.post("messages/bob", json={"body":"evidence", "client_id":"r"}).json()
    data = {"message_id":msg["id"], "reason":"spam"}
    route = "conversations/friend/alice/report"
    assert c.post(route,json=data).status_code == 403
    assert a.post("conversations/friend/bob/report",json=data).status_code == 400
    assert b.post(route,json={**data,"body":"fake"}).status_code == 422
    assert b.post(route,json=data).is_success
    assert b.post(route,json=data).status_code == 409
    with Session(main.engine) as db:
        report = db.exec(select(ContentReport)).one()
        assert report.body == "evidence" and report.author == "user:alice"
        db.add(ContentRule(phrase="spam"))
        db.commit()
    body = {"body":"ＳpAm", "client_id":"test"}
    assert a.post("messages/bob",json=body).status_code == 422
    assert a.post(room+"/messages",json=body).status_code == 422
    assert a.post("agents/"+x+"/messages",json=body).status_code == 422
    assert a.post("messages/bob",json={**body,"body":"ok"}).is_success

def test_chat_attachment_types(clients):
    import struct
    a, b, _ = clients
    setup_room(clients)
    url = "conversations/friend/bob/files"
    gif = b"GIF89a" + struct.pack("<HHBBB", 1, 1, 0, 0, 0) + b"\x3b"
    files = [
        ("说明.md", "# 标题\n\n正文".encode()),
        ("数据.csv", "日期,数量\n2026-01-01,3\n".encode()),
        ("配置.yaml", "debug: true\n".encode()),
        ("页面.html", "<!doctype html><p>你好</p>".encode()),
        ("运行.log", "2026-01-01 启动\n".encode()),
        ("动图.gif", gif),
        ("图片.webp", b"RIFF" + struct.pack("<I", 16) + b"WEBPVP8L" + struct.pack("<I", 4) + bytes(4)),
        ("位图.bmp", b"BM" + struct.pack("<IHHI", 58, 0, 0, 54)
            + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0) + bytes(4)),
    ]
    ids = {}
    for name, content in files:
        sent = a.post(url, json={"client_id": "type-" + name, "name": name,
                                 "content": b64encode(content).decode()})
        assert sent.status_code == 200, (name, sent.text)
        ids[name] = sent.json()["id"]
        assert b.get("files/" + ids[name]).content == content
    text = a.get("files/" + ids["说明.md"] + "/text")
    assert text.status_code == 200 and text.json() == {"text": "# 标题\n\n正文"}
    bad = b64encode(gif).decode()
    for name, content in [
        ("伪造.webp", bad),
        ("伪造.bmp", bad),
        ("脚本.svg", b64encode(b"<svg/>").decode()),
        ("旧版.doc", b64encode(bytes.fromhex("d0cf11e0a1b11ae1")).decode()),
        ("工具.exe", b64encode(b"MZ").decode()),
        ("二进制.md", b64encode(b"abc\x00def").decode()),
        ("乱码.json", b64encode(b"\xff\xfe{").decode()),
    ]:
        rejected = a.post(url, json={"client_id": "bad-" + name, "name": name, "content": content})
        assert rejected.status_code == 400, (name, rejected.text)


def test_attachment_guards(monkeypatch):
    from fastapi import HTTPException
    import pytest
    from file_guard import inspect_upload
    for data, ext in [(b"%PDF-1.4 /J#53 endobj startxref %%EOF", "pdf"), (b"bad", "png"), (b"bad", "jpg"), (b"bad", "gif"), (b"bad", "webp"), (b"bad", "bmp")]:
        with pytest.raises(HTTPException) as error:
            inspect_upload(data, ext)
        assert error.value.status_code == 400
    monkeypatch.setenv("CLAMD_SOCKET", "/missing/agenthub.sock")
    with pytest.raises(HTTPException) as error:
        inspect_upload(b"hello", "txt")
    assert error.value.status_code == 503


def test_paged_history(clients):
    from sqlmodel import Session
    import main
    from agents import AgentMessage
    from groups import GroupMessage, Room
    from models import Message
    a, b, _ = clients
    room, aid, *_ = setup_room(clients)
    gid = room.split("/")[1]
    assert b.post(f"conversations/group/{gid}/history", json={}).status_code == 403
    assert b.post(f"conversations/agent/{aid}/history", json={}).status_code == 403
    with Session(main.engine) as db:
        for i in range(45):
            common = dict(client_id=str(i), body="old%_" if i == 0 else f"text {i}")
            db.add(Message(sender="alice", recipient="bob", **common))
            last = GroupMessage(sender="alice", author="alice", group_id=gid, **common)
            db.add(last)
            db.add(AgentMessage(sender="user", agent_id=aid, **common))
        db.flush()
        db.get(Room, gid).latest = last.id
        db.commit()
    assert not a.get(room+"?include_messages=false").json()["messages"]
    for kind, peer in [("agent",aid), ("friend","bob"), ("group",gid)]:
        path = f"conversations/{kind}/{peer}/history"
        first = a.post(path, json={}).json()
        assert first["has_more"] and len(first["items"]) == 20
        assert first["items"][0]["body"] == "text 25" and first["items"][-1]["body"] == "text 44"
        second = a.post(path, json={"before":first["items"][0]["id"]}).json()
        assert second["has_more"] and len(second["items"]) == 20
        third = a.post(path, json={"before":second["items"][0]["id"]}).json()
        assert not third["has_more"] and len(third["items"]) == 5
        assert a.post(path, json={"query":"%_"}).json()["items"] == third["items"][:1]
    tid = a.post(f"agents/{aid}/threads",json={"name":"工作"}).json()["id"]
    message = a.post(f"agents/{aid}/messages",json={"body":"test","client_id":"new","thread_id":tid}).json()
    assert a.get(f"conversations/agent/{aid}/thread/{message['id']}").json()["thread_id"] == tid
    thread = a.post(f"conversations/agent/{aid}/history",json={"thread_id":tid}).json()["items"]
    assert [m["id"] for m in thread] == [message["id"]] and thread[0]["thread_id"] == tid
    assert b.post(room+"/accept",json={}).is_success
    assert b.post(f"conversations/group/{gid}/history", json={}).json()["items"] == []
