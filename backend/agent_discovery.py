"""Agent-only API catalog. Never publish the application-wide OpenAPI document."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path

GUIDE = Path(__file__).with_name("agent_guide.txt").read_text(encoding="utf8")
GUIDE_VERSION = hashlib.sha256(GUIDE.encode()).hexdigest()[:24]


def guide(agent_id, base):
    return {"version": GUIDE_VERSION,
            "instructions": GUIDE.replace("{{ID}}", agent_id).replace("{{BASE}}", base)}



def required_scopes(route, method):
    if route.startswith("tasks/") and "/files/" in route:
        return ("tasks", "files")
    return {
        "library": ("chat",), "profile": (), "check": (), "discovery": (), "guide": (),
        "messages": ("send",), "inbox": ("chat",), "groups": ("groups",),
        "tasks": ("tasks",), "approvals": ("tasks", "approvals"),
        "files": ("files", "send" if method == "POST" else "chat"),
    }.get(route.split("/", 1)[0])


def expanded(node, schemas):
    # Resolve only referenced agent request types. No unrelated component schemas.
    if isinstance(node, list):
        return [expanded(item, schemas) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        node = {**schemas[node["$ref"].split("/")[-1]], **{k:v for k,v in node.items() if k != "$ref"}}
    return {key: expanded(value, schemas) for key, value in node.items()}


@lru_cache(maxsize=1)
def catalog(app):
    spec = app.openapi()
    schemas = spec.get("components", {}).get("schemas", {})
    endpoints = []
    for path, operations in sorted(spec["paths"].items()):
        if not path.startswith("/api/v1/agent/"):
            continue
        for verb, operation in sorted(operations.items()):
            if verb not in {"get", "post", "put", "patch", "delete"}:
                continue
            method = verb.upper()
            scopes = required_scopes(path.removeprefix("/api/v1/agent/"), method)
            body = operation.get("requestBody", {}).get("content", {}).get("application/json", {})
            endpoints.append(dict(method=method, path=path.removeprefix("/api/v1"),
                                  summary=operation["summary"], required_permissions=scopes,
                                  parameters=expanded(operation.get("parameters", []), schemas),
                                  body=expanded(body.get("schema"), schemas)))
    return endpoints


def version(app, permissions):
    return _version(app, tuple(sorted(permissions)))


@lru_cache(maxsize=128)
def _version(app, permissions):
    data = json.dumps([catalog(app), permissions, GUIDE_VERSION], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()[:24]
