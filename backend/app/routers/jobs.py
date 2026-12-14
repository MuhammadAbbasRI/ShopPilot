"""POST /jobs/{name}: lets a timer start a job on the server (WBS Week 4: Payments and jobs, "GitHub Actions schedule").

The timer (.github/workflows/backend-jobs.yml) calls, for example:
    POST https://<test server>/api/v1/jobs/expire-bills       header  X-Jobs-Secret: <JOBS_SECRET>
Jobs work for ALL shops, so they do not use a shop login. They need the secret instead:
- JOBS_SECRET not set on the server -> this request does not exist (404);
- wrong or missing secret -> 403.
"""
import hmac

from fastapi import APIRouter, Depends, Header
from sqlalchemy import text

from ..config import settings
from ..db import get_conn
from ..errors import AppError
from ..services import weekly_summary

router = APIRouter(tags=["Jobs"])


@router.post("/jobs/{name}", summary="Run a timed job (expire-bills, weekly-summary); needs X-Jobs-Secret")
def run_job(name: str, send: bool = True, x_jobs_secret: str | None = Header(default=None),
            conn=Depends(get_conn)):
    if not settings.jobs_secret:
        raise AppError(404, "not_found", "Not found")
    if not x_jobs_secret or not hmac.compare_digest(x_jobs_secret, settings.jobs_secret):
        raise AppError(403, "forbidden", "Wrong job secret")
    if name == "expire-bills":
        return {"job": name, "expired": conn.execute(text("SELECT expire_old_bills()")).scalar_one()}
    if name == "weekly-summary":
        return {"job": name, **weekly_summary.run(conn, send=send)}
    raise AppError(404, "not_found", "Unknown job; use expire-bills or weekly-summary")
