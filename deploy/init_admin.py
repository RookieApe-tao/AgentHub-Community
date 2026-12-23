"""Prepare an isolated operator database role. Never replace existing credentials."""
from pathlib import Path
import os
import secrets

dest = Path(".env.admin")
fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("ADMIN_ALLOW_SETUP=1\n")
    f.write(f"ADMIN_DB_PASSWORD={secrets.token_hex(32)}\n")
