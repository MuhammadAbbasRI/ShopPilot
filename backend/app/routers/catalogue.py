"""GET /categories and GET /brands: the shared lists every shop uses."""
from fastapi import APIRouter, Depends
from sqlalchemy import text

from ..db import get_conn
from ..deps import CurrentUser, current_user

router = APIRouter(tags=["Products"])


@router.get("/categories")
def categories(user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    rows = conn.execute(text("""SELECT id, name, default_unit, track_serial_default, spec_keys, spec_types
                                FROM categories ORDER BY id""")).mappings().all()
    return {"items": [dict(r) for r in rows]}


@router.get("/brands")
def brands(user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    rows = conn.execute(text("SELECT id, name FROM brands ORDER BY id")).mappings().all()
    return {"items": [dict(r) for r in rows]}
