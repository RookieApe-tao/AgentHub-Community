from test_api import clients, register
from test_groups import setup_room
from test_messaging import upload


def test_personal_files_and_signature(clients):
    a, b, c = clients
    setup_room(clients)
    register(c, "clark")
    assert a.post("settings", json=dict(name="Alice", signature="你好", allow_requests=True)).is_success
    assert b.get("friends").json()[0]["signature"] == "你好"
    assert "signature" not in c.get("users/alice").json()
    fid = a.post("conversations/friend/bob/files", json=upload()).json()["id"]
    path = "personal/files"
    assert a.get(path).json()["used"] == 3
    assert a.get(path+"?q=%25").json()["items"] == []
    assert not b.get(path).json()["items"]
    assert b.post(path+"/"+fid+"/delete").status_code == 404
    assert a.post(path+"/"+fid+"/delete").is_success
    assert a.get(path).json()["used"] == 0
    assert b.get("files/"+fid).status_code == 404
    c.post("login", json=dict(id="alice", password="bad-password"))
    assert not a.get("personal/history").json()[0]["success"]
    assert all(r["success"] for r in b.get("personal/history").json())

def test_feedback_and_close(clients):
    a, b, c = clients
    register(a, "alice")
    credentials = dict(id="alice", password="private-passphrase")
    assert b.post("login", json=credentials).is_success
    assert a.post("personal/feedback", json={"body":"改进建议"}).is_success
    assert a.post("personal/close", json={**credentials, "id":"bob"}).status_code == 400
    assert a.post("personal/close", json=credentials).is_success
    assert b.get("me").status_code == 401
    assert c.post("login", json=credentials).status_code == 401

def test_delete_does_not_reset_upload_rate(clients):
    import main
    from sqlalchemy import text
    a, _, _ = clients
    setup_room(clients)
    with main.engine.begin() as db:
        db.execute(text("UPDATE opspolicy SET upload_rate=1 WHERE id=1"))
    path = "conversations/friend/bob/files"
    fid = a.post(path, json=upload()).json()["id"]
    assert a.post("personal/files/"+fid+"/delete").is_success
    assert a.post(path, json=upload("second")).status_code == 429
