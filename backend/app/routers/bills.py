"""Bills (WBS Week 3: Draft bill + Stock and khata, Ali)

GET   /bills                  bill list for Shahwaiz's orders board
GET   /bills/{id}             one bill with lines, payments and shop header (all Hannan's PDF needs)
PATCH /bills/{id}             replace the lines (the shopkeeper picks products for flagged items)
POST  /bills/{id}/send        Sarab's bot sends the invoice; restarts the 24-hour clock
POST  /bills/{id}/confirm     the customer's Confirm: exactly ONE bill number, stock down, khata up
GET   /bills/{id}/pdf         the invoice PDF, made by Hannan's pdf part when it is on the server
"""
import re
from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import AppError
from ..services import billing
from ..util import money, page_info

router = APIRouter(tags=["Orders and bills"])


def _db_message(e: DBAPIError) -> str:
    diag = getattr(getattr(e, "orig", None), "diag", None)
    return (getattr(diag, "message_primary", None) or str(e.orig)).strip()


# ------------------------------------------------------------------------------------------------
# GET /bills
# ------------------------------------------------------------------------------------------------
@router.get("/bills", summary="Bill list for the orders board")
def list_bills(status: str | None = None, payment_status: str | None = None, delivered: bool | None = None,
               customer_id: int | None = None, from_: date | None = Query(default=None, alias="from"),
               to: date | None = None,
               search: str | None = None, page: int = 1, page_size: int = 20,
               user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    billing.expire_due(conn, user.shop_id)
    where, params = ["b.shop_id = :sid"], {"sid": user.shop_id}
    if status:
        wanted = [s.strip() for s in status.split(",") if s.strip()]
        bad = [s for s in wanted if s not in ("draft", "sent", "confirmed", "cancelled", "expired")]
        if bad:
            raise AppError(422, "invalid_data", "Please check the highlighted fields",
                           {"fields": [{"field": "status", "code": "invalid_choice",
                                        "message": "Use draft, sent, confirmed, cancelled or expired"}]})
        where.append("b.status = ANY(:statuses)")
        params["statuses"] = wanted
    if payment_status:
        if payment_status not in ("unpaid", "partial", "paid"):
            raise AppError(422, "invalid_data", "Please check the highlighted fields",
                           {"fields": [{"field": "payment_status", "code": "invalid_choice",
                                        "message": "Use unpaid, partial or paid"}]})
        where.append("ps.payment_status = :pstatus")
        params["pstatus"] = payment_status
    if delivered is not None:
        where.append("b.delivered_at IS NOT NULL" if delivered else "b.delivered_at IS NULL")
    if customer_id is not None:
        where.append("b.customer_id = :cid")
        params["cid"] = customer_id
    if from_ is not None:
        where.append("b.created_at >= CAST(:dfrom AS date)")
        params["dfrom"] = from_
    if to is not None:
        where.append("b.created_at < CAST(:dto AS date) + 1")
        params["dto"] = to
    if search and search.strip():
        s = search.strip().lstrip("#")
        if s.isdigit():
            where.append("(b.bill_no = :sno OR b.id = :sno)")
            params["sno"] = int(s)
        else:
            where.append("lower(c.name) LIKE :sname")
            params["sname"] = "%" + s.lower() + "%"
    limit, offset = page_info(page, page_size)
    base = f"""FROM bills b JOIN bill_payment_status ps ON ps.bill_id = b.id
               LEFT JOIN customers c ON c.id = b.customer_id WHERE {' AND '.join(where)}"""
    total = conn.execute(text("SELECT count(*) " + base), params).scalar_one()
    rows = conn.execute(text(f"""
        SELECT b.id, b.bill_no, b.status, ps.payment_status, b.delivered_at, b.total, ps.paid, ps.due,
               b.created_at, b.confirmed_at, b.customer_id, c.name AS customer_name, c.phone AS customer_phone,
               (SELECT count(*) FROM bill_items i WHERE i.bill_id = b.id) AS items_count,
               EXISTS (SELECT 1 FROM bill_items i WHERE i.bill_id = b.id AND i.needs_review) AS needs_review
        {base} ORDER BY b.created_at DESC, b.id DESC LIMIT :limit OFFSET :offset"""),
        {**params, "limit": limit, "offset": offset}).mappings().all()
    return {"items": [{
        "id": r["id"], "bill_no": r["bill_no"], "status": r["status"], "payment_status": r["payment_status"],
        "is_delivered": r["delivered_at"] is not None, "total": money(r["total"]), "paid": money(r["paid"]),
        "due": money(r["due"]), "created_at": r["created_at"], "confirmed_at": r["confirmed_at"],
        "customer": ({"id": r["customer_id"], "name": r["customer_name"], "phone": r["customer_phone"]}
                     if r["customer_id"] is not None else None),
        "items_count": r["items_count"], "needs_review": r["needs_review"]} for r in rows],
        "page": max(1, page), "page_size": limit, "total": total}


# ------------------------------------------------------------------------------------------------
# GET /bills/{id}
# ------------------------------------------------------------------------------------------------
@router.get("/bills/{bill_id}", summary="One bill with lines, payments and shop header")
def get_bill(bill_id: int, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    billing.expire_due(conn, user.shop_id)
    return billing.bill_detail(conn, user.shop_id, bill_id)


# ------------------------------------------------------------------------------------------------
# PATCH /bills/{id}
# ------------------------------------------------------------------------------------------------
class LineIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=100000)
    discount_pct: float | None = Field(default=None, ge=0, le=100)   # empty = the customer's usual discount


class BillPatch(BaseModel):
    lines: list[LineIn] | None = Field(default=None, min_length=1, max_length=50)
    customer_change_request: bool = False     # true = the customer tapped Change (two changes at most)
    show_tax: bool | None = None              # show or hide the tax line on this bill only
    customer_id: int | None = None            # pick the customer (e.g. after the Customer finder asked)


@router.patch("/bills/{bill_id}", summary="Replace the lines of a draft or sent bill")
def patch_bill(bill_id: int, body: BillPatch, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    billing.expire_due(conn, user.shop_id)
    b = conn.execute(text("SELECT * FROM bills WHERE id = :id AND shop_id = :sid FOR UPDATE"),
                     {"id": bill_id, "sid": user.shop_id}).mappings().first()
    if b is None:
        raise AppError(404, "not_found", "Bill not found")
    if b["status"] not in ("draft", "sent"):
        raise AppError(409, "bill_not_editable", f"A {b['status']} bill cannot be changed",
                       {"status": b["status"]})

    if body.customer_change_request:
        if b["change_count"] >= 2:
            raise AppError(409, "change_limit_reached", "The customer has already changed this bill twice")
        conn.execute(text("UPDATE bills SET change_count = change_count + 1 WHERE id = :id"), {"id": bill_id})

    customer_id = b["customer_id"]
    if "customer_id" in body.model_fields_set:
        customer_id = body.customer_id
        billing.customer_for_bill(conn, user.shop_id, customer_id)
        conn.execute(text("UPDATE bills SET customer_id = :cid WHERE id = :id"), {"cid": customer_id, "id": bill_id})
    if "show_tax" in body.model_fields_set:
        conn.execute(text("UPDATE bills SET show_tax = :st WHERE id = :id"), {"st": body.show_tax, "id": bill_id})

    if body.lines is not None:
        customer = billing.customer_for_bill(conn, user.shop_id, customer_id)
        new_lines = []
        for n, ln in enumerate(body.lines):
            if billing.product_for_line(conn, user.shop_id, ln.product_id) is None:
                raise AppError(422, "invalid_data", "Please check the highlighted fields",
                               {"fields": [{"field": f"lines[{n}].product_id", "code": "not_found",
                                            "message": "No product with this id in your shop"}]})
            new_lines.append(billing.price_line(conn, user.shop_id, customer, product_id=ln.product_id,
                                                text_said=None, quantity=ln.quantity, unit_said=None,
                                                confidence=None, matcher_review=None,
                                                discount_pct=ln.discount_pct, picked_by_shopkeeper=True))
        conn.execute(text("DELETE FROM bill_items WHERE bill_id = :id"), {"id": bill_id})
        billing.insert_lines(conn, user.shop_id, bill_id, new_lines)
    return billing.bill_detail(conn, user.shop_id, bill_id)


# ------------------------------------------------------------------------------------------------
# POST /bills/{id}/send
# ------------------------------------------------------------------------------------------------
SEND_ERRORS = [   # (words in the database's message, code from the API list, message for the shopkeeper)
    ("has no customer", "customer_missing", "Choose the customer before sending"),
    ("has no WhatsApp number", "customer_no_phone", "This customer has no WhatsApp number; print the bill instead"),
    ("has not agreed", "consent_missing", "This customer has not agreed to get bills on WhatsApp (or replied STOP)"),
    ("must check first", "lines_need_review", "Some lines are unknown items or have price 0; pick the products first"),
    ("has no lines", "lines_need_review", "The bill has no lines"),
    ("cannot be sent", "bill_not_sendable", "Only a draft or sent bill can be sent"),
]


@router.post("/bills/{bill_id}/send", summary="Send the invoice (again); restarts the expiry clock")
def send_bill(bill_id: int, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    billing.expire_due(conn, user.shop_id)
    billing.bill_exists(conn, user.shop_id, bill_id)
    try:
        with conn.begin_nested():
            conn.execute(text("SELECT send_bill(:sid, :bid)"), {"sid": user.shop_id, "bid": bill_id})
    except DBAPIError as e:
        msg = _db_message(e)
        for words, code, nice in SEND_ERRORS:
            if words in msg:
                raise AppError(409, code, nice)
        raise
    return billing.bill_detail(conn, user.shop_id, bill_id)


# ------------------------------------------------------------------------------------------------
# POST /bills/{id}/confirm  (WBS: "Confirm makes exactly one numbered bill, even if tapped twice")
# ------------------------------------------------------------------------------------------------
CONFIRM_ERRORS = [
    (r"expired at", "bill_expired", "This invoice has expired; send a new one"),
    (r"is (cancelled|expired); it cannot be confirmed", "bill_not_confirmable", "This bill can no longer be confirmed"),
    (r"must check first", "lines_need_review", "Some lines are unknown items or have price 0; pick the products first"),
    (r"has no lines", "lines_need_review", "The bill has no lines"),
    (r"monthly bill limit", "bill_limit_reached", "The Free plan's monthly bill limit is reached"),
]


@router.post("/bills/{bill_id}/confirm", summary="Customer tapped Confirm: number the bill, stock out, khata Dr")
def confirm_bill(bill_id: int, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    # Lock the bill first. A second tap at the same moment waits here, then sees "confirmed".
    before = conn.execute(text("SELECT status, bill_no FROM bills WHERE id = :id AND shop_id = :sid FOR UPDATE"),
                          {"id": bill_id, "sid": user.shop_id}).mappings().first()
    if before is None:
        raise AppError(404, "not_found", "Bill not found")
    if before["status"] == "confirmed":
        return {"bill_id": bill_id, "bill_no": before["bill_no"], "status": "confirmed", "already_confirmed": True}
    try:
        with conn.begin_nested():
            # ONE transaction in the database: bill number, stock movements ('sale'), khata debit.
            bill_no = conn.execute(text("SELECT confirm_bill(:sid, :bid, :uid)"),
                                   {"sid": user.shop_id, "bid": bill_id, "uid": user.user_id}).scalar_one()
    except DBAPIError as e:
        msg = _db_message(e)
        for pattern, code, nice in CONFIRM_ERRORS:
            if re.search(pattern, msg):
                raise AppError(409, code, nice)
        raise
    return {"bill_id": bill_id, "bill_no": bill_no, "status": "confirmed", "already_confirmed": False}


# ------------------------------------------------------------------------------------------------
# GET /bills/{id}/pdf  (the PDF itself is Hannan's work: pdf/invoice.py)
# ------------------------------------------------------------------------------------------------
@router.get("/bills/{bill_id}/pdf", summary="The invoice PDF (made from GET /bills/{bill_id})",
            response_class=Response)
def bill_pdf(bill_id: int, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    billing.expire_due(conn, user.shop_id)
    bill = billing.bill_json(conn, user.shop_id, bill_id)
    try:
        from pdf.invoice import make_invoice_pdf          # Hannan's part, in the repo's pdf/ folder
    except (ImportError, OSError):                      # not merged yet, or WeasyPrint/Pango not installed
        raise AppError(503, "pdf_not_ready", "The PDF part is not on this server yet (Hannan's pdf/ folder)")
    from fastapi.encoders import jsonable_encoder

    from .shop import shop_dict
    shop = jsonable_encoder(shop_dict(conn, user.shop_id))
    name = f"bill_{bill['bill_no']}.pdf" if bill["bill_no"] else f"invoice_ref_{bill['id']}.pdf"
    return Response(make_invoice_pdf(bill, shop), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"'})
