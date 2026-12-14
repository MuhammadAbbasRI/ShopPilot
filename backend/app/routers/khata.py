"""GET /customers/{customer_id}/khata  (WBS Week 3: Stock and khata, Ali; used by Shahwaiz and Abbas)

The khata is the customer's ledger (the shop's "khata"):
  debit  (Dr) = the customer owes MORE   (a confirmed bill = sale on udhaar)
  credit (Cr) = the customer owes LESS   (a payment, a cancelled bill)
  running balance = all debits minus all credits so far; above 0 = the customer owes the shop.
The running balance is worked out by the database (view khata_ledger), never typed, so it cannot be wrong.
"""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import AppError
from ..util import money

router = APIRouter(tags=["Customers"])


@router.get("/customers/{customer_id}/khata", summary="Khata ledger with running balance")
def customer_khata(customer_id: int, from_: date | None = Query(default=None, alias="from"), to: date | None = None,
                   user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    c = conn.execute(text("""SELECT c.id, c.name, c.phone, cb.balance FROM customers c
                             JOIN customer_balances cb ON cb.customer_id = c.id
                             WHERE c.id = :id AND c.shop_id = :sid"""),
                     {"id": customer_id, "sid": user.shop_id}).mappings().first()
    if c is None:
        raise AppError(404, "not_found", "Customer not found")

    # The running balance is worked out over ALL entries first; the dates only choose which rows to show,
    # so the first row shown still carries the balance brought forward.
    where, params = ["k.shop_id = :sid", "k.customer_id = :cid"], {"sid": user.shop_id, "cid": customer_id}
    if from_ is not None:
        where.append("k.entry_at >= CAST(:dfrom AS date)")
        params["dfrom"] = from_
    if to is not None:
        where.append("k.entry_at < CAST(:dto AS date) + 1")
        params["dto"] = to
    rows = conn.execute(text(f"""
        SELECT k.id, k.entry_at, k.entry_type, k.description, k.bill_id, b.bill_no, k.payment_id,
               k.debit, k.credit, k.running_balance
        FROM khata_ledger k LEFT JOIN bills b ON b.id = k.bill_id
        WHERE {' AND '.join(where)} ORDER BY k.entry_at, k.id"""), params).mappings().all()
    return {
        "customer": {"id": c["id"], "name": c["name"], "phone": c["phone"]},
        "balance": money(c["balance"]),
        "entries": [{"id": r["id"], "entry_at": r["entry_at"], "entry_type": r["entry_type"],
                     "description": r["description"], "bill_id": r["bill_id"], "bill_no": r["bill_no"],
                     "payment_id": r["payment_id"], "debit": money(r["debit"]), "credit": money(r["credit"]),
                     "running_balance": money(r["running_balance"])} for r in rows],
    }
