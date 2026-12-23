import main
from account_security import RateLimits, drain
from test_api import clients, register


def test_one_time_recovery(clients, monkeypatch):
    monkeypatch.setattr(main.security_api,"limits",RateLimits())
    a,b,_=clients
    register(a,"recover")
    assert b.post("login",json={"id":"recover","password":"private-passphrase"}).is_success
    def generate():
        return a.post("recovery/generate",json={"password":"private-passphrase"}).json()["code"]
    first,second=generate(),generate()
    data=dict(id="recover",code=first,new_password="new-secret",confirm_password="new-secret")
    assert b.post("recovery/reset",json=data).status_code==400
    assert b.post("recovery/reset",json={**data,"id":"absent"}).status_code==400
    data["code"]=second
    assert a.post("recovery/reset",json=data).is_success
    assert b.post("recovery/reset",json=data).status_code==400
    assert a.get("me").status_code==b.get("me").status_code==401
    assert a.post("login",json={"id":"recover","password":"new-secret"}).is_success
    assert a.post("recovery/reset",json=data).status_code==400
    assert a.post("recovery/reset",json=data).status_code==400
    assert a.post("recovery/reset",json=data).status_code==400
    assert a.post("recovery/reset",json=data).status_code==429


def test_delivery_queue(clients, monkeypatch):
    a,b,_=clients
    register(a,"push_a")
    register(b,"push_b")
    monkeypatch.setattr(main.security_api,"configured",lambda: True)
    sent=[]
    def delivery(sub):
        sent.append(sub.owner)
        return 201
    monkeypatch.setattr(main.security_api,"deliver",delivery)
    keys={"auth":"a"*22,"p256dh":"b"*87}
    assert b.post("push/subscribe",json={"endpoint":"https://localhost/test","keys":keys}).status_code==422
    assert b.post("push/subscribe",json={"endpoint":"https://fcm.googleapis.com/mock","keys":keys}).is_success
    assert a.post("friends/push_b",json={"action":"request"}).is_success
    assert drain(main.engine)
    assert sent==["push_b"]
    assert b.post("push/unsubscribe").is_success
    assert not drain(main.engine)


def test_ip_policy_and_login_threshold(clients):
    from sqlalchemy import text
    from sqlmodel import Session
    import main
    owner, other, _ = clients
    register(owner, "alice")
    with Session(main.engine) as db:
        db.execute(text("UPDATE platformsettings SET login_limit=1"))
        db.execute(text("INSERT INTO ipblock VALUES ('192.0.2.1','test',CURRENT_TIMESTAMP,'2099-01-01')"))
        db.commit()
    headers = {"X-Real-IP":"::ffff:192.0.2.1"}
    assert owner.get("me", headers=headers).status_code == 403
    assert owner.get("me").is_success
    assert owner.get("health", headers=headers).is_success
    assert owner.post("logout", headers=headers).is_success
    payload = {"id":"alice", "password":"wrongpassword"}
    assert other.post("login",json=payload).status_code == 401
    assert other.post("login",json=payload).status_code == 429
