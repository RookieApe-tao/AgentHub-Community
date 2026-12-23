import json
from cryptography.fernet import Fernet
import httpx
import pytest
from sqlmodel import Session, select

import connectors as c
import main
from test_api import clients, register
from test_agents import create


@pytest.fixture
def setup(clients, monkeypatch):
    a, b, bot = clients
    register(a, "alice")
    register(b, "bob")
    path, token = create(a)
    aid = path.split("/")[1]
    monkeypatch.setenv("HUB_CONNECTORS", json.dumps({"Mock": "https://example.org/v1/chat/completions"}))
    monkeypatch.setenv("HUB_CONNECTOR_KEY", Fernet.generate_key().decode())
    return a, b, bot, path, token, f"connectors/{aid}"


def configure(a, url):
    data = {"mode": "api", "model": "example", "secret": "private-key", "provider": "Mock"}
    assert a.post(url, json=dict(data, provider="http://private")).status_code == 422
    result = a.post(url, json=data)
    assert result.is_success, result.text
    assert result.json()["configured"] and "private-key" not in result.text


def test_stream(setup, monkeypatch):
    a, b, bot, path, token, url = setup
    configure(a, url)
    assert b.get(url).status_code == 404
    calls = []

    def packets(endpoint, key, payload):
        assert key == "private-key"
        calls.append(payload)
        yield None, {"x-ratelimit-remaining-requests": "7"}
        yield {"choices": [{"delta": {"content": "Hi"}}]}, None
        yield {"choices": [{"delta": {"content": "!"}}], "usage": {"total_tokens": 7, "cost": 0.002}}, None

    monkeypatch.setattr(c, "packets", packets)
    thread = a.post(path+"/threads", json={"name": "second"}).json()["id"]
    data = {"client_id": "1", "body": "hello", "thread_id": thread}
    for _ in range(2):
        assert a.post(path + "/messages", json=data).is_success
    assert len(calls) == 1
    assert a.get(url+"/latest").json() is None
    assert a.get(url).json()["remaining"] == 7
    task = a.get(url+"/latest", params={"thread":thread}).json()
    assert task["state"] == "done" and task["text"] == "Hi!" and task["tokens"] == 7
    assert b.get(url+"/latest", params={"prompt":task["prompt"]}).status_code == 404
    assert bot.get("agent/inbox", headers=token).json()["items"] == []
    assert a.post(f"{url}/{task['prompt']}/again").is_success
    assert len(calls) == 2
    assert len(a.get(path+"/messages").json()) == 4
    with Session(main.engine) as db:
        assert "private-key" not in db.exec(select(c.Connector)).one().encrypted


def test_failure_and_stop(setup, monkeypatch):
    a, b, bot, path, token, url = setup
    configure(a, url)
    for i, error in enumerate([httpx.ReadTimeout("private-key"), EOFError()]):
        def packets(*args):
            raise error
        monkeypatch.setattr(c, "packets", packets)
        assert a.post(url+"/ask", json={"client_id":str(i),"body":"test"}).is_success
        failed = a.get(url+"/latest").json()
        assert failed["state"] == "failed" and "private-key" not in failed["error"]

    def stopped(*args):
        yield {"choices":[{"delta":{"content":"partial"}}]}, None
        status = a.get(url+"/latest").json()
        assert status["text"] == "partial"
        route = f"{url}/{status['prompt']}/stop"
        assert b.post(route).status_code == 404
        assert a.post(route).json()["state"] == "cancelled"
        yield {"choices":[{"delta":{"content":"later"}}]}, None
    monkeypatch.setattr(c, "packets", stopped)
    a.post(url+"/ask", json={"client_id":"3","body":"test"})
    assert a.get(url+"/latest").json()["state"] == "cancelled"
    assert all(m["sender"]=="user" for m in a.get(path+"/messages").json())


def test_poll_and_batch(setup):
    a, b, bot, path, token, url = setup
    data = {"client_id":"id","body":"test"}
    mid = a.post(url+"/ask", json=data).json()["prompt"]
    for _ in range(2):
        assert bot.get("agent/inbox", headers=token).json()["items"][0]["id"] == mid
    bot.post("agent/inbox/ack", json={"event_ids":[mid]}, headers=token)
    assert a.get(url+"/latest").json()["acked"]
    assert bot.post("agent/messages", headers=token, json={"body":"ok","client_id":f"answer.{mid}"}).is_success
    assert a.get(url+"/latest").json()["text"] == "ok"
    assert a.post(path+"/messages", json=dict(body="normal", client_id="normal")).is_success
    normal = bot.get("agent/inbox", headers=token).json()["items"][0]
    assert normal["body"] == "normal" and normal["context_messages"] == []
    aid = path.split("/")[1]
    for action in ("pause", "resume"):
        result = a.post("connectors/batch", json={"ids":[aid,"unknown"],"action":action}).json()
        assert result["unknown"] == "助手不可用"
        if action == "pause":
            assert a.post(url+"/ask", json=dict(data,client_id="2")).status_code == 409
    configure(a, url)
    a.post(path+"/revoke")
    assert a.post(url+"/ask", json=dict(data,client_id="3")).status_code == 409


def test_sse_transport(monkeypatch):
    client = httpx.Client

    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            yield b': ping\r\ndata: {"choices":[{"delta":{"con'
            yield 'tent":"答复"}}]}\r\n\r\ndata: [DONE]\n'.encode()

    def handler(request):
        assert request.headers["authorization"] == "Bearer private-key"
        if json.loads(request.content)["stream"]:
            return httpx.Response(200, stream=Stream())
        return httpx.Response(200, stream=httpx.ByteStream(b'{"choices":[{"message":{"content":"hi"}}]}'))

    monkeypatch.setattr(httpx, "Client", lambda **opts:client(transport=httpx.MockTransport(handler), **opts))
    for stream, field, expected in [(True,"delta","答复"), (False,"message","hi")]:
        packets = list(c.packets("https://example.org/v1/chat/completions", "private-key", {"stream":stream}))
        assert len(packets) == 2
        assert packets[1][0]["choices"][0][field]["content"] == expected
