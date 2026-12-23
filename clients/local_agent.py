# SPDX-License-Identifier: Apache-2.0
# License: https://www.apache.org/licenses/LICENSE-2.0
"""Minimal opt-in HTTP poller. No shell, no tools and no remote file access."""
import os
import sys
import time
from urllib.parse import urlsplit

import httpx


def run():
    origin = os.environ["HUB_URL"].rstrip("/")
    parsed = urlsplit(origin)
    local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise ValueError
    if parsed.path or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError
    with httpx.Client(base_url=origin+"/api/v1/agent/", trust_env=False,
                      headers={"Authorization":"Bearer "+os.environ["HUB_TOKEN"]}) as hub:
        hub.get("check").raise_for_status()
        version = None
        interval = 30
        while True:
            profile = hub.get("profile").raise_for_status().json()
            if profile.get("discovery_version") and profile["discovery_version"] != version:
                catalog = hub.get("discovery").raise_for_status().json()
                allowed = {e["path"] for e in catalog["endpoints"] if e["allowed"]}
                if not {"/agent/inbox", "/agent/messages", "/agent/inbox/ack"} <= allowed:
                    raise PermissionError
                version = catalog["version"]
            requested = profile.get("sync_interval_seconds", profile.get("poll_seconds"))
            if type(requested) is int and 15 <= requested <= 86400 and requested != interval:
                interval = requested
                print("同步周期已调整为", interval, "秒")
            for question in hub.get("inbox").raise_for_status().json()["items"]:
                mid = question["id"]
                reply = "连接正常"
                if os.getenv("LOCAL_MODEL"):
                    messages = [{"role": "assistant" if m["sender"] == "agent" else "user",
                                 "content": m["body"]} for m in question.get("context_messages", [])]
                    messages.append({"role": "user", "content": question["body"]})
                    # Separate client to prevent forwarding Hub credentials.
                    result = httpx.post("http://127.0.0.1:11434/v1/chat/completions",
                        json={"model":os.environ["LOCAL_MODEL"], "stream":False,
                              "messages":messages},
                        timeout=120, trust_env=False).raise_for_status()
                    reply = result.json()["choices"][0]["message"]["content"]
                # Stable ID prevents duplicate replies after interrupted ack.
                hub.post("messages", json={"body":reply[:4000], "thread_id":question.get("thread_id",""),
                         "client_id":f"answer.{mid}"}).raise_for_status()
                hub.post("inbox/ack", json={"event_ids":[mid]}).raise_for_status()
                print("已回复并确认", mid)
            if "--once" in sys.argv:
                return
            time.sleep(interval)


if __name__ == "__main__":
    try:
        run()
    except Exception:
        sys.exit("同步失败，请核对站点、认证、助手权限与本地模型。未确认项会保留。")
