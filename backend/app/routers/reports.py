"""Dashboard numbers (WBS Week 4: Dashboard data, Ali; used by Shahwaiz's Sales reports and Sarab's bot)

GET /reports/summary?period=today|week|month   headline numbers
GET /reports/sales-by-day?from=&to=            one row per day, also days with no sales (for a chart)
GET /reports/top-products?from=&to=&limit=     best-selling products
GET /reports/unpaid                            customers who owe money, biggest first
Bill history and khata are already served by GET /bills and GET /customers/{id}/khata (Week 3).
"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import AppError
from ..services import reports

router = APIRouter(tags=["Reports"])
MAX_DAYS = 366


def _bad(field: str, message: str) -> AppError:
    return AppError(422, "invalid_data", "Please check the highlighted fields",
                    {"fields": [{"field": field, "code": "invalid", "message": message}]})


def _range(conn, d_from: date | None, d_to: date | None) -> tuple[date, date]:
    """Empty dates = the last 7 days up to today (Pakistan time)."""
    d_to = d_to or reports.today_pk(conn)
    d_from = d_from or d_to - timedelta(days=6)
    if d_from > d_to:
        raise _bad("from", "'from' must be on or before 'to'")
    if (d_to - d_from).days >= MAX_DAYS:
        raise _bad("from", f"Choose at most {MAX_DAYS} days")
    return d_from, d_to


@router.get("/reports/summary", summary="Headline numbers for today, this week or this month")
def report_summary(period: str = "today", user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    if period not in ("today", "week", "month"):
        raise _bad("period", "Use today, week or month")
    d_from, d_to = reports.period_range(period, reports.today_pk(conn))
    return {"period": period, **reports.summary(conn, user.shop_id, d_from, d_to)}


@router.get("/reports/sales-by-day", summary="Sales per day for a chart")
def report_sales_by_day(from_: date | None = Query(default=None, alias="from"), to: date | None = None,
                        user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    d_from, d_to = _range(conn, from_, to)
    return {"from": d_from.isoformat(), "to": d_to.isoformat(),
            "days": reports.sales_by_day(conn, user.shop_id, d_from, d_to)}


@router.get("/reports/top-products", summary="Best-selling products")
def report_top_products(from_: date | None = Query(default=None, alias="from"), to: date | None = None,
                        limit: int = Query(default=10, ge=1, le=50),
                        user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    d_from, d_to = _range(conn, from_, to)
    return {"from": d_from.isoformat(), "to": d_to.isoformat(),
            "items": reports.top_products(conn, user.shop_id, d_from, d_to, limit)}


@router.get("/reports/unpaid", summary="Customers who owe money, biggest first")
def report_unpaid(user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    return reports.unpaid(conn, user.shop_id)
