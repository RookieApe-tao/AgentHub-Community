"""Password handling adapted from the FastAPI template (LICENSE.fastapi-template)."""
from hashlib import sha256
from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()
dummy_hash = password_hash.hash("invalid-account-placeholder")


def get_password_hash(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()
