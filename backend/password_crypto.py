"""Bcrypt password hashing (native bcrypt lib — avoids passlib + bcrypt 5.x breakage)."""

import bcrypt


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(plain: str, hashed: str | bytes) -> bool:
    if isinstance(hashed, str):
        digest = hashed.encode("utf-8")
    else:
        digest = hashed
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), digest)
    except (ValueError, TypeError):
        return False
