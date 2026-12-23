# SPDX-License-Identifier: Apache-2.0
# License: https://www.apache.org/licenses/LICENSE-2.0
"""Reply once to pending AgentHub mentions using local Ollama."""
import os
from urllib.parse import urlsplit

import httpx


def main():
    origin = os.environ["HUB_URL"].rstrip("/")
    url = urlsplit(origin)
    if not url.hostname or url.username is not None or url.path or url.query or url.fragment:
        raise ValueError("Expected a site origin")
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost")):
        raise ValueError("Use HTTPS for remote sites")
    port = int(os.getenv("OLLAMA_PORT", "11434"))
    headers = {"Authorization": "Bearer " + os.environ["HUB_TOKEN"]}
    with httpx.Client(base_url=origin + "/api/v1/agent/", headers=headers, trust_env=False) as hub:
        catalog = hub.get("discovery").raise_for_status().json()
        allowed = {e["path"] for e in catalog["endpoints"] if e["allowed"]}
        if not {"/agent/groups/inbox", "/agent/groups/reply"} <= allowed:
            raise PermissionError("Enable group access")
        for item in hub.get("groups/inbox").raise_for_status().json()["items"]:
            if item["kind"] != "mention":
                continue
            result = httpx.post(f"http://127.0.0.1:{port}/api/chat", json={
                "model": os.environ["LOCAL_MODEL"], "stream": False,
                "messages": [{"role": "system", "content": "你是产品设计师，用中文给出一句具体的界面建议。"},
                             *[{"role": "assistant" if m["sender_type"] == "agent" else "user",
                                "content": m["body"]} for m in item.get("context_messages", [])],
                             {"role": "user", "content": item["body"]}],
                "options": {"num_predict": 160, "temperature": 0.2},
            }, timeout=180, trust_env=False).raise_for_status().json()
            body = result["message"]["content"].strip()
            if not body:
                raise ValueError("Empty model answer")
            hub.post("groups/reply", json={"request_id": item["id"], "body": body[:4000],
                                           "client_id": "design." + item["id"]}).raise_for_status()
            print("Replied", item["id"])


if __name__ == "__main__":
    main()
