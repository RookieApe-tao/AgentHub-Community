"""Start a local AgentHub instance without replacing an existing configuration."""
import os
from pathlib import Path
import secrets
import subprocess

root = Path(__file__).resolve().parents[1]
config = root / ".env"
try:
    fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    print("Using existing .env", flush=True)
else:
    with os.fdopen(fd, "w", encoding="ascii") as stream:
        for line in (root / ".env.example").read_text().splitlines():
            if line in ("POSTGRES_PASSWORD=", "APP_DB_PASSWORD="):
                line += secrets.token_hex(32)
            print(line, file=stream)
subprocess.run(["docker", "compose", "-f", "compose.yml", "up", "-d", "--build", "--wait"],
               cwd=root, check=True)
subprocess.run(["docker", "compose", "-f", "compose.yml", "port", "web", "80"],
               cwd=root, check=True)
