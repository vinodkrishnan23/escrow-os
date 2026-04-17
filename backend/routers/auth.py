from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from db.mongo import get_db
from deps import create_access_token
from password_crypto import verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginBody(BaseModel):
    # str (not EmailStr): demo accounts use .local etc., which email-validator rejects
    email: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


@router.post("/login")
async def login(body: LoginBody):
    db = get_db()
    user = await db.users.find_one({"email": str(body.email)})
    if not user or not user.get("password_hash"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    if not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    token = create_access_token(
        user["user_id"],
        user.get("role", "escrow_bank"),
        list(user.get("deal_ids") or []),
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user_id": user["user_id"],
        "role": user.get("role"),
    }


@router.post("/refresh")
async def refresh():
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Not implemented in MVP")


@router.post("/logout")
async def logout():
    return {"ok": True}
