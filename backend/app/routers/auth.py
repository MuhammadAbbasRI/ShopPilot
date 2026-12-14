"""POST /auth/login and GET /auth/me  (WBS: Backend setup and login, Login page)."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import AppError
from ..security import create_token, verify_password
from ..config import settings
from ..util import normalize_phone
from .shop import shop_dict

router = APIRouter(tags=["Login"])


class LoginIn(BaseModel):
    phone: str = Field(min_length=7, max_length=20, examples=["+923000000001"])
    password: str = Field(min_length=1, max_length=72)     # bcrypt reads at most 72 bytes


WRONG = AppError(401, "wrong_login", "Phone number or password is wrong")


@router.post("/auth/login")
def login(body: LoginIn, conn=Depends(get_conn)):
    try:
        phone = normalize_phone(body.phone)
    except ValueError:
        raise WRONG
    user = conn.execute(text("""
        SELECT u.id, u.shop_id, u.name, u.phone, u.role, u.password_hash, u.is_active, s.name AS shop_name,
               s.is_active AS shop_active
        FROM users u JOIN shops s ON s.id = u.shop_id WHERE u.phone = :phone"""), {"phone": phone}).mappings().first()
    # Same answer for "no such user" and "wrong password", so nobody can find out which numbers exist.
    if user is None or not verify_password(body.password, user["password_hash"]):
        raise WRONG
    if not (user["is_active"] and user["shop_active"]):
        raise AppError(401, "account_disabled", "This account is switched off. Please contact the shop owner")
    conn.execute(text("UPDATE users SET last_login_at = now() WHERE id = :id"), {"id": user["id"]})
    return {"access_token": create_token(user["id"], user["shop_id"], user["role"]),
            "token_type": "bearer", "expires_in": settings.jwt_expire_seconds,
            "user": {"id": user["id"], "name": user["name"], "phone": user["phone"], "role": user["role"]},
            "shop": {"id": user["shop_id"], "name": user["shop_name"]}}


@router.get("/auth/me")
def me(user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    return {"user": {"id": user.user_id, "name": user.name, "phone": user.phone, "role": user.role},
            "shop": shop_dict(conn, user.shop_id)}
