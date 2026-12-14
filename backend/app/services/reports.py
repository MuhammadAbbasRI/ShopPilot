"""Numbers for the dashboard (WBS Week 4: Dashboard data) and the weekly WhatsApp summary (Payments and jobs).

Every number is worked out from the real records, in Pakistan time (the database session is Asia/Karachi):
  a sale      = a CONFIRMED bill, counted on the day it was confirmed (cancelled bills are not sales)
  money in    = a CONFIRMED payment, counted on the day it was confirmed (a screenshot counts after Paid)
  unpaid      = the khata: every customer whose balance is above 0
"""
from datetime import date, timedelta

from sqlalchemy import text

from ..util import money


def period_range(period: str, today: date) -> tuple[date, date]:
    """today -> today only; week -> the last 7 days up to today; month -> from the 1st of this month."""
    if period == "today":
        return today, today
    if period == "week":
        return today - timedelta(days=6), today
    return today.replace(day=1), today


def today_pk(conn) -> date:
    return conn.execute(text("SELECT CURRENT_DATE")).scalar_one()     # session time zone = Asia/Karachi


def summary(conn, shop_id: int, d_from: date, d_to: date) -> dict:
    p = {"sid": shop_id, "f": d_from, "t": d_to}
    sales = conn.execute(text("""
        SELECT count(*) AS bills, COALESCE(sum(total), 0) AS sales, COALESCE(sum(discount_total), 0) AS discount
        FROM bills WHERE shop_id = :sid AND status = 'confirmed'
          AND CAST(confirmed_at AS date) BETWEEN :f AND :t"""), p).mappings().one()
    received = conn.execute(text("""
        SELECT COALESCE(sum(amount), 0) FROM payments WHERE shop_id = :sid AND status = 'confirmed'
          AND CAST(COALESCE(checked_at, received_at) AS date) BETWEEN :f AND :t"""), p).scalar_one()
    unpaid = conn.execute(text("SELECT COALESCE(sum(balance), 0) FROM customer_balances "
                               "WHERE shop_id = :sid AND balance > 0"), p).scalar_one()
    pending = conn.execute(text("SELECT count(*) FROM payments WHERE shop_id = :sid AND status = 'pending_check'"),
                           p).scalar_one()
    stock = dict(conn.execute(text("""
        SELECT s.stock_status, count(*) FROM products p JOIN product_stock_status s ON s.product_id = p.id
        WHERE p.shop_id = :sid AND p.is_active GROUP BY s.stock_status"""), p).all())
    return {"from": d_from.isoformat(), "to": d_to.isoformat(), "bills_confirmed": sales["bills"],
            "sales_total": money(sales["sales"]), "discount_total": money(sales["discount"]),
            "money_received": money(received), "unpaid_total_all_customers": money(unpaid),
            "pending_payment_checks": pending,
            "stock_alerts": {k: stock.get(k, 0) for k in ("low", "out", "unknown")}}


def sales_by_day(conn, shop_id: int, d_from: date, d_to: date) -> list[dict]:
    rows = conn.execute(text("""
        SELECT CAST(d AS date) AS day, count(b.id) AS bills, COALESCE(sum(b.total), 0) AS sales
        FROM generate_series(CAST(:f AS date), CAST(:t AS date), interval '1 day') AS d
        LEFT JOIN bills b ON b.shop_id = :sid AND b.status = 'confirmed' AND CAST(b.confirmed_at AS date) = CAST(d AS date)
        GROUP BY d ORDER BY d"""), {"sid": shop_id, "f": d_from, "t": d_to}).mappings().all()
    return [{"date": r["day"].isoformat(), "bills": r["bills"], "sales_total": money(r["sales"])} for r in rows]


def top_products(conn, shop_id: int, d_from: date, d_to: date, limit: int) -> list[dict]:
    rows = conn.execute(text("""
        SELECT i.product_id, p.display_name, sum(i.quantity) AS qty, sum(i.line_total) AS sales
        FROM bill_items i JOIN bills b ON b.id = i.bill_id JOIN products p ON p.id = i.product_id
        WHERE b.shop_id = :sid AND b.status = 'confirmed' AND CAST(b.confirmed_at AS date) BETWEEN :f AND :t
        GROUP BY i.product_id, p.display_name
        ORDER BY sum(i.line_total) DESC, sum(i.quantity) DESC, i.product_id
        LIMIT :lim"""), {"sid": shop_id, "f": d_from, "t": d_to, "lim": limit}).mappings().all()
    return [{"product_id": r["product_id"], "display_name": r["display_name"], "quantity": int(r["qty"]),
             "sales_total": money(r["sales"])} for r in rows]


def unpaid(conn, shop_id: int) -> dict:
    rows = conn.execute(text("""
        SELECT c.id, c.name, c.phone, c.customer_type, cb.balance, ob.bill_no, ob.since
        FROM customer_balances cb JOIN customers c ON c.id = cb.customer_id
        LEFT JOIN LATERAL (
            SELECT b.bill_no, CAST(b.confirmed_at AS date) AS since
            FROM bills b JOIN bill_payment_status ps ON ps.bill_id = b.id
            WHERE b.shop_id = c.shop_id AND b.customer_id = c.id AND b.status = 'confirmed' AND ps.due > 0
            ORDER BY b.confirmed_at, b.id LIMIT 1) ob ON true
        WHERE cb.shop_id = :sid AND cb.balance > 0
        ORDER BY cb.balance DESC, c.id"""), {"sid": shop_id}).mappings().all()
    items = [{"customer": {"id": r["id"], "name": r["name"], "phone": r["phone"]}, "customer_type": r["customer_type"],
              "balance": money(r["balance"]), "oldest_unpaid_bill_no": r["bill_no"],
              "oldest_unpaid_since": r["since"].isoformat() if r["since"] else None} for r in rows]
    return {"total": money(sum(r["balance"] for r in rows)) if rows else 0.0, "items": items}
