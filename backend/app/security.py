"""Passwords and login tokens.

- Passwords are stored only as a bcrypt hash (a one-way scramble). We can check a password,
  but nobody (not even us) can read it back.
- After login the user gets a token (JWT). It says WHO the user is and WHICH SHOP they belong to,
  and it is signed with JWT_SECRET so nobody can change it.
"""
import time
import bcrypt
import jwt

from .config import settings

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:            # not a real bcrypt hash (e.g. the demo placeholder)
        return False


def create_token(user_id: int, shop_id: int, role: str) -> str:
    now = int(time.time())
    payload = {"sub": str(user_id), "shop_id": shop_id, "role": role,
               "iat": now, "exp": now + settings.jwt_expire_seconds}
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    """Raises jwt.PyJWTError if the token is wrong, changed or expired."""
    return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
