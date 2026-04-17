from typing import Annotated

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from config import get_settings
from db.mongo import get_db

security = HTTPBearer(auto_error=False)


def create_access_token(sub: str, role: str, deal_ids: list[str]) -> str:
    from datetime import datetime, timedelta, timezone

    s = get_settings()
    if not s.jwt_secret:
        raise RuntimeError("Set JWT_SECRET for auth (spec Appendix A)")
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=s.jwt_access_token_expire_minutes)
    payload = {"sub": sub, "role": role, "deal_ids": deal_ids, "exp": exp, "type": "access"}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm_hs256)


def decode_token(token: str) -> dict:
    s = get_settings()
    return jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm_hs256])


async def get_current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
) -> dict:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_token(creds.credentials)
    except JWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    if payload.get("type") != "access":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token type")
    db = get_db()
    user = await db.users.find_one({"user_id": payload["sub"]})
    if not user or not user.get("is_active", True):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User inactive or missing")
    return user


async def get_current_user_sse(
    request: Request,
    access_token: Annotated[str | None, Query()] = None,
) -> dict:
    """Bearer header (preferred) or `access_token` query for EventSource-style clients."""
    token: str | None = None
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if auth and auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not token and access_token:
        token = access_token.strip()
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_token(token)
    except JWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    if payload.get("type") != "access":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token type")
    db = get_db()
    user = await db.users.find_one({"user_id": payload["sub"]})
    if not user or not user.get("is_active", True):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User inactive or missing")
    return user


def require_roles(*roles: str):
    async def _inner(user: Annotated[dict, Depends(get_current_user)]) -> dict:
        if user.get("role") not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        return user

    return _inner


async def deal_accessible(deal_id: str, user: dict) -> dict:
    db = get_db()
    deal = await db.deals.find_one({"deal_id": deal_id})
    if not deal:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Deal not found")
    if user.get("role") == "escrow_bank":
        return deal
    allowed = set(user.get("deal_ids") or [])
    if deal_id not in allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No access to this deal")
    return deal
