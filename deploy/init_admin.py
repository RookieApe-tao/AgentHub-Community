"""Provision the one operator locally. Run with Python and argon2-cffi."""
from getpass import getpass
from pathlib import Path
import os
import secrets
from argon2 import PasswordHasher

dest = Path(".env.admin")
if dest.exists():
    raise SystemExit("Operator already configured. Existing file was not changed.")
pwd = getpass("Operator password (16+ characters): ")
if len(pwd) < 16 or pwd != getpass("Repeat password: "):
    raise SystemExit("Invalid length or mismatched passwords.")
fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("ADMIN_ID=momo\n")
    f.write(f"ADMIN_PASSWORD_HASH='{PasswordHasher().hash(pwd)}'\n")
    f.write(f"ADMIN_DB_PASSWORD={secrets.token_hex(32)}\n")
