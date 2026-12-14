"""After the sale (WBS Week 4: Payments and jobs, Ali)

POST /bills/{id}/payments           money for a bill: cash (confirmed now) or a screenshot (waits for Paid / Not paid)
POST /payments/{id}/check           the shopkeeper taps Paid or Not paid on a screenshot (Sarab's Payment check)
POST /customers/{id}/payments       money towards the khata with no bill
POST /bills/{id}/deliver            mark a confirmed bill delivered (dashboard, Abbas's "Ali ka order deliver")
GET  /customers/{id}/reminder-link  one-tap WhatsApp reminder (free: wa.me link with Sarab's text)

How the khata changes (the database does it, so it can never be forgotten):
  a confirmed payment -> khata CREDIT (the customer owes less). A screenshot changes nothing until Paid.
"""
from datetime import datetime
from typing import Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import AppError
from ..services import billing, sarab_messages
from ..util import money

router = APIRouter(tags=["Payments and delivery"])
PK = ZoneInfo("Asia/Karachi")
Method = Literal["cash", "bank_transfer", "jazzcash", "easypaisa", "cheque", "card", "other"]


def _day_month(t: datetime) -> str:
    """'7 Dec' in Pakistan time (written by hand: '%-d' does not work on Windows)."""
    t = t.astimezone(PK)
    return f"{t.day} {t:%b}"


def _db_message(e: DBAPIError) -> str:
    diag = getattr(getattr(e, "orig", None), "diag", None)
    return (getattr(diag, "message_primary", None) or str(e.orig)).strip()


def payment_out(conn, shop_id: int, payment_id: int) -> dict:
    p = conn.execute(text("""SELECT id, bill_id, customer_id, amount, method, reference, proof_media_id, status,
                                    received_at, checked_at
                             FROM payments WHERE id = :id AND shop_id = :sid"""),
                     {"id": payment_id, "sid": shop_id}).mappings().one()
    return {**dict(p), "amount": money(p["amount"])}


def bill_money(conn, bill_id: int) -> dict:
    b = conn.execute(text("SELECT bill_id, bill_no, total, paid, due, payment_status FROM bill_payment_status "
                          "WHERE bill_id = :id"), {"id": bill_id}).mappings().one()
    return {"id": b["bill_id"], "bill_no": b["bill_no"], "total": money(b["total"]), "paid": money(b["paid"]),
            "due": money(b["due"]), "payment_status": b["payment_status"]}


def customer_balance(conn, customer_id: int | None):
    if customer_id is None:
        return None                                       # walk-in sale: no khata
    return money(conn.execute(text("SELECT balance FROM customer_balances WHERE customer_id = :id"),
                              {"id": customer_id}).scalar_one())


# ------------------------------------------------------------------------------------------------
# POST /bills/{id}/payments
# ------------------------------------------------------------------------------------------------
class BillPaymentIn(BaseModel):
    method: Method
    amount: float | None = Field(default=None, gt=0, le=100_000_000)   # cash: required. screenshot: leave empty
    reference: str | None = Field(default=None, max_length=100)
    proof_media_id: str | None = Field(default=None, max_length=200)   # WhatsApp id of the screenshot

    @field_validator("proof_media_id", "reference")
    @classmethod
    def _blank_is_none(cls, v):
        return v.strip() or None if isinstance(v, str) else v


SCREENSHOT_ERRORS = [
    ("expired at", 409, "bill_expired", "This invoice has expired; send a new one"),
    ("must check first", 409, "lines_need_review", "Some lines must be checked by the shopkeeper first"),
    ("monthly bill limit", 409, "bill_limit_reached", "The Free plan's monthly bill limit is reached"),
    ("already paid", 409, "already_paid", "This bill is already fully paid"),
    ("cannot be recorded", 409, "bill_not_confirmed", "A payment needs a confirmed bill"),
    ("cannot be confirmed", 409, "bill_not_confirmed", "A payment needs a confirmed bill"),
]


@router.post("/bills/{bill_id}/payments", status_code=201, summary="Record a payment for a bill (cash, or a screenshot to check)")
def bill_payment(bill_id: int, body: BillPaymentIn, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    billing.expire_due(conn, user.shop_id)
    b = conn.execute(text("SELECT id, status, customer_id FROM bills WHERE id = :id AND shop_id = :sid FOR UPDATE"),
                     {"id": bill_id, "sid": user.shop_id}).mappings().first()
    if b is None:
        raise AppError(404, "not_found", "Bill not found")

    if body.proof_media_id:                               # ---- screenshot from the customer (Sarab's bot)
        if body.amount is not None:
            raise AppError(422, "invalid_data", "Please check the highlighted fields",
                           {"fields": [{"field": "amount", "code": "not_allowed",
                                        "message": "Leave the amount empty for a screenshot: it is the full amount due"}]})
        was_sent = b["status"] == "sent"
        try:
            with conn.begin_nested():
                pay_id = conn.execute(text("SELECT record_screenshot(:sid, :bid, :media, :method, :uid)"),
                                      {"sid": user.shop_id, "bid": bill_id, "media": body.proof_media_id,
                                       "method": body.method, "uid": user.user_id}).scalar_one()
        except DBAPIError as e:
            msg = _db_message(e)
            for words, status, code, nice in SCREENSHOT_ERRORS:
                if words in msg:
                    raise AppError(status, code, nice)
            raise
        payment = payment_out(conn, user.shop_id, pay_id)
        if payment["bill_id"] != bill_id:
            raise AppError(409, "screenshot_used", "This screenshot was already used for another bill",
                           {"bill_id": payment["bill_id"]})
        now_status = conn.execute(text("SELECT status FROM bills WHERE id = :id"), {"id": bill_id}).scalar_one()
        return {"payment": payment, "confirmed_by_screenshot": was_sent and now_status == "confirmed",
                "bill": bill_money(conn, bill_id), "customer_balance": customer_balance(conn, b["customer_id"])}

    # ---- cash (or any money the shopkeeper has really received): confirmed now
    if body.amount is None:
        raise AppError(422, "invalid_data", "Please check the highlighted fields",
                       {"fields": [{"field": "amount", "code": "missing", "message": "How much was received?"}]})
    if b["status"] != "confirmed":
        raise AppError(409, "bill_not_confirmed", f"A payment needs a confirmed bill (this one is {b['status']})")
    due = bill_money(conn, bill_id)["due"]
    if round(body.amount, 2) > due:
        raise AppError(422, "invalid_data", "Please check the highlighted fields",
                       {"fields": [{"field": "amount", "code": "more_than_due",
                                    "message": f"Only Rs {sarab_messages.rs(due)} is due on this bill. "
                                               "Record extra money as a khata payment."}]})
    pay_id = conn.execute(text("""
        INSERT INTO payments (shop_id, bill_id, amount, method, reference, status, checked_by_user_id, checked_at)
        VALUES (:sid, :bid, :amount, :method, :ref, 'confirmed', :uid, now()) RETURNING id"""),
        {"sid": user.shop_id, "bid": bill_id, "amount": round(body.amount, 2), "method": body.method,
         "ref": body.reference, "uid": user.user_id}).scalar_one()
    return {"payment": payment_out(conn, user.shop_id, pay_id), "bill": bill_money(conn, bill_id),
            "customer_balance": customer_balance(conn, b["customer_id"])}


# ------------------------------------------------------------------------------------------------
# POST /payments/{id}/check
# ------------------------------------------------------------------------------------------------
class CheckIn(BaseModel):
    result: Literal["paid", "not_paid"]


@router.post("/payments/{payment_id}/check", summary="Shopkeeper taps Paid or Not paid on a screenshot")
def check_payment(payment_id: int, body: CheckIn, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    p = conn.execute(text("SELECT id, bill_id, customer_id, amount, status FROM payments "
                          "WHERE id = :id AND shop_id = :sid FOR UPDATE"),
                     {"id": payment_id, "sid": user.shop_id}).mappings().first()
    if p is None:
        raise AppError(404, "not_found", "Payment not found")
    wanted = "confirmed" if body.result == "paid" else "rejected"
    if p["status"] != "pending_check":
        if p["status"] == wanted:                         # the same button tapped twice: same answer, nothing new
            return _check_answer(conn, user.shop_id, p)
        raise AppError(409, "already_checked", f"This payment was already marked {p['status']}",
                       {"status": p["status"]})
    if wanted == "confirmed" and p["bill_id"] is not None:
        # Lock the bill, then check: if cash was recorded after the screenshot came, Paid would pay twice.
        conn.execute(text("SELECT 1 FROM bills WHERE id = :id FOR UPDATE"), {"id": p["bill_id"]})
        if money(p["amount"]) > bill_money(conn, p["bill_id"])["due"]:
            raise AppError(409, "more_than_due", "Since the screenshot came, other money was recorded for this bill; "
                           "the screenshot amount is now more than the amount due. Check the bill first.")
    conn.execute(text("""UPDATE payments SET status = :st, checked_by_user_id = :uid, checked_at = now()
                         WHERE id = :id"""), {"st": wanted, "uid": user.user_id, "id": payment_id})
    return _check_answer(conn, user.shop_id, p)


def _check_answer(conn, shop_id: int, p) -> dict:
    out = {"payment": payment_out(conn, shop_id, p["id"])}
    if p["bill_id"] is not None:
        out["bill"] = bill_money(conn, p["bill_id"])
    out["customer_balance"] = customer_balance(conn, p["customer_id"])
    return out


# ------------------------------------------------------------------------------------------------
# POST /customers/{id}/payments
# ------------------------------------------------------------------------------------------------
class KhataPaymentIn(BaseModel):
    amount: float = Field(gt=0, le=100_000_000)
    method: Method
    reference: str | None = Field(default=None, max_length=100)


@router.post("/customers/{customer_id}/payments", status_code=201, summary="Payment towards the khata with no bill")
def khata_payment(customer_id: int, body: KhataPaymentIn, user: CurrentUser = Depends(current_user),
                  conn=Depends(get_conn)):
    if conn.execute(text("SELECT 1 FROM customers WHERE id = :id AND shop_id = :sid"),
                    {"id": customer_id, "sid": user.shop_id}).first() is None:
        raise AppError(404, "not_found", "Customer not found")
    pay_id = conn.execute(text("""
        INSERT INTO payments (shop_id, customer_id, amount, method, reference, status, checked_by_user_id, checked_at)
        VALUES (:sid, :cid, :amount, :method, :ref, 'confirmed', :uid, now()) RETURNING id"""),
        {"sid": user.shop_id, "cid": customer_id, "amount": round(body.amount, 2), "method": body.method,
         "ref": body.reference, "uid": user.user_id}).scalar_one()
    return {"payment": payment_out(conn, user.shop_id, pay_id), "customer_balance": customer_balance(conn, customer_id)}


# ------------------------------------------------------------------------------------------------
# POST /bills/{id}/deliver
# ------------------------------------------------------------------------------------------------
@router.post("/bills/{bill_id}/deliver", summary="Mark a confirmed bill delivered")
def deliver_bill(bill_id: int, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    b = conn.execute(text("SELECT status, delivered_at FROM bills WHERE id = :id AND shop_id = :sid FOR UPDATE"),
                     {"id": bill_id, "sid": user.shop_id}).mappings().first()
    if b is None:
        raise AppError(404, "not_found", "Bill not found")
    if b["status"] != "confirmed":
        raise AppError(409, "bill_not_confirmed", f"Only a confirmed bill can be delivered (this one is {b['status']})")
    if b["delivered_at"] is not None:
        raise AppError(409, "already_delivered", "This bill was already marked delivered",
                       {"delivered_at": b["delivered_at"].isoformat()})
    conn.execute(text("UPDATE bills SET delivered_at = now() WHERE id = :id"), {"id": bill_id})
    return billing.bill_detail(conn, user.shop_id, bill_id)


# ------------------------------------------------------------------------------------------------
# GET /customers/{id}/reminder-link
# ------------------------------------------------------------------------------------------------
@router.get("/customers/{customer_id}/reminder-link", summary="One-tap WhatsApp payment reminder link")
def reminder_link(customer_id: int, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    c = conn.execute(text("""SELECT c.id, c.name, c.phone, cb.balance, s.name AS shop
                             FROM customers c JOIN customer_balances cb ON cb.customer_id = c.id
                             JOIN shops s ON s.id = c.shop_id
                             WHERE c.id = :id AND c.shop_id = :sid"""),
                     {"id": customer_id, "sid": user.shop_id}).mappings().first()
    if c is None:
        raise AppError(404, "not_found", "Customer not found")
    if c["balance"] <= 0:
        raise AppError(409, "nothing_due", "This customer owes nothing")
    if not c["phone"]:
        raise AppError(409, "customer_no_phone", "This customer has no WhatsApp number")
    oldest = conn.execute(text("""
        SELECT b.bill_no, b.confirmed_at FROM bills b JOIN bill_payment_status ps ON ps.bill_id = b.id
        WHERE b.shop_id = :sid AND b.customer_id = :cid AND b.status = 'confirmed' AND ps.due > 0
        ORDER BY b.confirmed_at, b.id LIMIT 1"""), {"sid": user.shop_id, "cid": customer_id}).mappings().first()
    words = sarab_messages.reminder_text(
        name=c["name"], shop=c["shop"], balance=sarab_messages.rs(c["balance"]),
        bill_no=oldest["bill_no"] if oldest else "-",
        date=_day_month(oldest["confirmed_at"] if oldest else datetime.now(PK)))
    return {"customer_id": c["id"], "balance": money(c["balance"]), "phone": c["phone"], "text": words,
            "wa_me_link": "https://wa.me/" + c["phone"].lstrip("+") + "?text=" + quote(words, safe="")}
