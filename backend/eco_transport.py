"""Trusted operator endpoints only. Never expose addresses, credentials or transport errors."""
import hashlib
import hmac
import json
import os
import re
from http.client import HTTPSConnection
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, model_validator
from typing import Literal


class Endpoint(BaseModel, extra="forbid"):
    kind: Literal["mcp", "webhook", "wecom", "qq"]
    url: str = ""
    secret: str = ""
    app_id: str = ""
    channel: str = ""
    tool: str = ""
    stop_tool: str = ""
    mode: Literal["read", "write"] = "write"
    workspace: str = ""
    ops: bool = False

    @model_validator(mode="after")
    def validate_endpoint(self):
        if self.kind == "qq":
            if not (self.app_id.isdecimal() and self.channel.isdecimal() and self.secret):
                raise ValueError()
        elif self.kind == "wecom":
            if not re.fullmatch(r"[\w-]+", self.secret):
                raise ValueError()
        else:
            https(self.url)
            if self.kind == "mcp" and not self.tool:
                raise ValueError()
        if self.workspace:
            https(self.workspace)
        return self

    def stamp(self):
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


class Config(BaseModel, extra="forbid"):
    owners: dict[str, dict[str, Endpoint]] = Field(default_factory=dict)
    attempts: int = Field(4, ge=1, le=10)
    interval: int = Field(5, ge=1, le=300)
    disk_percent: int = Field(90, ge=1, le=100)


def config():
    raw = os.getenv("HUB_ECOSYSTEM")
    if not raw:
        return Config()
    try:
        cfg = Config.model_validate_json(raw)
        for destinations in cfg.owners.values():
            for key in destinations:
                if not re.fullmatch(r"[\w.-]{1,64}", key):
                    raise ValueError()
        return cfg
    except Exception:
        raise RuntimeError("HUB_ECOSYSTEM 配置无效") from None


def https(url):
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username is not None or u.fragment:
        raise ValueError()
    return u


def post(url, payload, headers=None):
    u = https(url)
    connection = HTTPSConnection(u.hostname, u.port, timeout=8)
    try:
        connection.request("POST", (u.path or "/") + ("?" + u.query if u.query else ""),
                           payload, {"Content-Type": "application/json", **(headers or {})})
        r = connection.getresponse()
        if not 200 <= r.status < 300:
            raise ValueError()
        if r.headers.get_content_type() == "text/event-stream":
            parts = []
            total = 0
            for line in iter(lambda: r.readline(262145), b""):
                total += len(line)
                if total > 262144:
                    raise ValueError()
                if line.startswith(b"data:"):
                    parts.append(line[5:].strip())
                if not line.strip() and parts:
                    obj = json.loads(b"\n".join(parts))
                    if "id" in obj:
                        return obj, r.headers
                    parts.clear()
            raise ValueError()
        data = r.read(262145)
        if len(data) > 262144:
            raise ValueError()
        if not headers or "Accept" in headers:
            return json.loads(data) if data else {}, r.headers
        if "X-Hub-Event" in headers:
            return {}, r.headers
        return json.loads(data), r.headers
    finally:
        connection.close()


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode()


def call(endpoint, arguments, operation_id, *, cancel=False):
    headers = {"Accept": "application/json, text/event-stream"}
    if endpoint.secret:
        headers["Authorization"] = "Bearer " + endpoint.secret

    def rpc(method, params, number=None):
        data = dict(jsonrpc="2.0", method=method, params=params)
        if number:
            data["id"] = number
        response, h = post(endpoint.url, encode(data), headers)
        if number:
            if response.get("id") != number or response.get("jsonrpc") != "2.0" or "error" in response:
                raise ValueError()
            return response["result"], h

    version = "2025-06-18"
    result, h = rpc("initialize", dict(protocolVersion=version, capabilities={},
                                       clientInfo=dict(name="AgentHub", version="1")), 1)
    if result["protocolVersion"] != version or "tools" not in result["capabilities"]:
        raise ValueError()
    headers["MCP-Protocol-Version"] = version
    if h.get("Mcp-Session-Id"):
        headers["Mcp-Session-Id"] = h["Mcp-Session-Id"]
    rpc("notifications/initialized", {})
    headers["Idempotency-Key"] = ("stop-" if cancel else "") + operation_id
    result, _ = rpc("tools/call", dict(name=endpoint.stop_tool if cancel else endpoint.tool,
                                       arguments=arguments), 2)
    if result.get("isError"):
        raise ValueError()
    if cancel:
        ack = result.get("structuredContent", {})
        return ack.get("operation_id") == operation_id and ack.get("stopped") is True
    return [str(item["text"]) for item in result["content"] if item.get("type") == "text"]


EVENTS = {"failed": "任务失败", "approval": "有待审批操作", "ops.disk": "磁盘占用达到阈值",
          "ops.cpu": "CPU 占用达到阈值", "ops.memory": "内存占用达到阈值",
          "ops.stale": "监控快照缺失或过期", "ops.backup": "备份缺失或过期"}


def notify(endpoint, delivery):
    summary = f"AgentHub · {EVENTS[delivery.event]} {endpoint.workspace}".strip()
    if endpoint.kind == "webhook":
        body = encode(dict(id=delivery.id, event=delivery.event, summary=summary))
        headers = {"X-Hub-Event": delivery.event, "Idempotency-Key": delivery.id}
        if endpoint.secret:
            headers["X-Hub-Signature"] = hmac.new(endpoint.secret.encode(), body, "sha256").hexdigest()
        post(endpoint.url, body, headers)
    elif endpoint.kind == "wecom":
        result, _ = post("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=" + endpoint.secret,
                         encode(dict(msgtype="text", text=dict(content=summary))))
        if result["errcode"] != 0:
            raise ValueError()
    elif endpoint.kind == "qq":
        token, _ = post("https://bots.qq.com/app/getAppAccessToken",
                        encode(dict(appId=endpoint.app_id, clientSecret=endpoint.secret)))
        result, _ = post(f"https://api.sgroup.qq.com/channels/{endpoint.channel}/messages",
                         encode(dict(content=summary)),
                         {"Authorization": "QQBot " + token["access_token"], "X-Union-Appid": endpoint.app_id})
        if not result.get("id"):
            raise ValueError()
    else:
        raise ValueError()
