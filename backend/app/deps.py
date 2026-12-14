"""Who is calling? Every protected request must send:  Authorization: Bearer <token>

The shop ALWAYS comes from the token, never from the request. That is what keeps each
shop's data separate: a shopkeeper cannot ask for another shop's data by changing an id.
"""
from dataclasses import dataclass

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text

from .db import get_conn
from .errors import AppError
from .security import decode_token

bearer = HTTPBearer(auto_error=False)


@dataclass
class CurrentUser:
    user_id: int
    shop_id: int
    role: str
    name: str
    phone: str


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer), conn=Depends(get_conn)) -> CurrentUser:
    if cred is None or cred.scheme.lower() != "bearer":
        raise AppError(401, "not_logged_in", "Please log in first")
    try:
        data = decode_token(cred.credentials)
        user_id, shop_id = int(data["sub"]), int(data["shop_id"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise AppError(401, "not_logged_in", "Your login has expired or is not valid. Please log in again")
    row = conn.execute(text("""
        SELECT u.id, u.shop_id, u.role, u.name, u.phone
        FROM users u JOIN shops s ON s.id = u.shop_id
        WHERE u.id = :uid AND u.shop_id = :sid AND u.is_active AND s.is_active"""),
        {"uid": user_id, "sid": shop_id}).mappings().first()
    if row is None:                       # user removed, switched off, or moved to another shop
        raise AppError(401, "not_logged_in", "Your login is no longer valid. Please log in again")
    return CurrentUser(row["id"], row["shop_id"], row["role"], row["name"], row["phone"])
