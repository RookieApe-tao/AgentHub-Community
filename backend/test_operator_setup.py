"""First-run operator setup must be local-authorized, exclusive and persistent."""
import importlib.util
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pwdlib import PasswordHash


def console(monkeypatch, folder, name="", hashed="", allow="1"):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ADMIN_STATE_DIR", str(folder))
    monkeypatch.setenv("ADMIN_ALLOW_SETUP", allow)
    monkeypatch.setenv("ADMIN_ID", name)
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hashed)
    path = Path(__file__).parents[1] / "admin" / "main.py"
    spec = importlib.util.spec_from_file_location("operator_setup_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_setup_once(tmp_path, monkeypatch):
    module = console(monkeypatch, tmp_path)
    client = TestClient(module.app)
    url = "/api/v1/setup"
    assert client.get(url).json() == {"required": True}
    login = dict(id="test.operator", password=secrets.token_urlsafe(24))
    assert client.post("/api/v1/login", json=login).status_code == 401
    def submit(code):
        return client.post(url, json=dict(login, code=code)).status_code

    assert submit("invalid") == 403
    expired = module.issue_setup_code()
    ticket = module.ticket_file
    ticket.write_text(json.dumps(dict(digest=module.digest(expired), expires=0)))
    assert submit(expired) == 403
    code = module.issue_setup_code()
    assert code not in ticket.read_text()
    body = dict(login, code=code)
    assert client.post(url, json=body, headers={"Origin": "https://example.org"}).status_code == 403
    assert client.post(url, json=dict(body, password="short")).status_code == 422
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(submit, [code, code])) == [200, 409]
    assert not ticket.exists()
    assert login["password"] not in module.account_file.read_text()
    assert client.get("/api/v1/me").status_code == 401
    restarted = console(monkeypatch, tmp_path)
    assert restarted.operator == login["id"]
    assert restarted.passwords.verify(login["password"], restarted.secret)
    assert TestClient(restarted.app).get(url).json() == {"required": False}
    assert TestClient(restarted.app).post(url, json=body).status_code == 409
    with pytest.raises(SystemExit):
        restarted.issue_setup_code()


def test_existing_or_incomplete_config(tmp_path, monkeypatch):
    hashed = PasswordHash.recommended().hash(secrets.token_urlsafe(24))
    existing = console(monkeypatch, tmp_path, "existing", hashed)
    assert existing.secret == hashed
    assert TestClient(existing.app).get("/api/v1/setup").json() == {"required": False}
    for name, value, allow in [("existing", "", "1"), ("", hashed, "1"), ("", "", "0")]:
        with pytest.raises(RuntimeError):
            console(monkeypatch, tmp_path, name, value, allow)
