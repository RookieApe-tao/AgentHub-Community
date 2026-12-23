"""Live smoke test with two model servers and a disposable local AgentHub."""
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import httpx

from api_smoke import check, credentials, test_origin


def run():
    base = test_origin()
    root = Path(__file__).resolve().parents[1]
    os.environ["LOCAL_MODEL"]  # Require a specific Ollama model before creating accounts.
    with httpx.Client(base_url=base + "/api/v1", headers={"Origin": base},
                      trust_env=False, timeout=20) as user:
        check(user.post("/register", json=credentials()))
        bots = [check(user.post("/agents", json={"name": name}))
                for name in ("小禾设计", "小蓝测试")]
        ids = [bot["agent"]["id"] for bot in bots]
        group = check(user.post("/groups", json={"name": "周五上线小组", "agent_ids": ids}))
        path = "/groups/" + group["id"]
        check(user.post(path + "/messages", json={
            "body": "给任务加一个稍后提醒按钮，该怎么做？", "agent_ids": ids,
            "client_id": uuid4().hex,
        }))
        commands = [[sys.executable, "examples/ollama_group.py"], ["node", "examples/llama_group.mjs"]]
        for bot, cmd in zip(bots, commands):
            env = dict(os.environ, HUB_URL=base, HUB_TOKEN=bot["token"])
            subprocess.run(cmd, env=env, cwd=root, timeout=220, check=True)
            subprocess.run(cmd, env=env, cwd=root, timeout=30, check=True)
        messages = check(user.get(path))["messages"]
        assert len(messages) == 3
        assert [msg["agent_id"] for msg in messages[1:]] == ids
        assert all(msg["body"].strip() for msg in messages[1:])
        print("PASS two distinct agents, one reply each after repeated polling")


if __name__ == "__main__":
    run()
