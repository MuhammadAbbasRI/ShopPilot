"""GET /health: is the server up, and can it reach the database? (No login needed.)"""
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from ..config import settings
from ..db import engine

router = APIRouter(tags=["System"])


@router.get("/health")
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok", "version": settings.app_version}
    except Exception:
        return JSONResponse({"status": "error", "database": "unreachable", "version": settings.app_version},
                            status_code=503)
