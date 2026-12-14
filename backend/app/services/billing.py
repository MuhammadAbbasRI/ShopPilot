"""Billing: turn matched order items into bill lines, and read a whole bill back.

WBS Week 3 (Ali):
  Draft bill      - a read order becomes a bill for the matched customer, with prices and totals.
                    Unknown or unsure items are flagged (needs_review). Unconfirmed invoices expire.
  Stock and khata - Confirm makes exactly one numbered bill (the database function confirm_bill does
                    the stock and khata in one transaction; see routers/bills.py).

PRICE RULES (database design v1.3, never mixed up):
  retail_price    = the company's printed price (MRP), copied from the product.
  unit_price      = the rate actually charged for one unit:
                      shop customer (dealer) + product has a wholesale price -> the wholesale price;
                      everyone else -> the retail price.
  discount_pct    = the customer's own discount, else the shop's default for the customer type.
                    A dealer gets this discount ALSO on the wholesale price (decided 14 Dec 2026):
                    retail 10,000, wholesale 9,000, dealer 7%  ->  9,000 - 630 = Rs 8,370.
  tax             = INSIDE the price (like the MRP). The database works out tax_amount and the totals.
"""
from decimal import ROUND_HALF_UP, Decimal

from fastapi.encoders import jsonable_encoder
from sqlalchemy import text

from ..errors import AppError
from ..util import money, warranty_text

# If the matcher sends no needs_review, anything below this confidence is flagged for the shopkeeper.
# When Abbas's Product matcher sends needs_review itself, his answer is used instead.
REVIEW_BELOW = 0.7

# The customer said one unit, the product is sold by another. Only safe, exact conversions.
# ("2 darjan" of a charger sold by the piece -> 24 pieces; Abbas's open question 1.)
UNIT_TO_PIECES = {"dozen": 12, "pair": 2}

CENT = Decimal("0.01")


def _round(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------------------------------------
# Expiry: "Unconfirmed invoices expire after 24 hours."
# ------------------------------------------------------------------------------------------------
def expire_due(conn, shop_id: int) -> int:
    """Mark this shop's sent invoices whose time is over as expired. Called before bills are read,
    sent or confirmed, so the answer is right even if the expiry job has not run yet.
    (The job `python -m app.jobs expire-bills` does the same for every shop.)"""
    return conn.execute(text("""
        UPDATE bills SET status = 'expired'
        WHERE shop_id = :sid AND status = 'sent' AND expires_at IS NOT NULL AND expires_at <= now()"""),
        {"sid": shop_id}).rowcount


# ------------------------------------------------------------------------------------------------
# Prices for one line
# ------------------------------------------------------------------------------------------------
def customer_for_bill(conn, shop_id: int, customer_id: int | None) -> dict | None:
    if customer_id is None:
        return None
    c = conn.execute(text("""SELECT id, name, phone, customer_type, discount_pct
                             FROM customers WHERE id = :id AND shop_id = :sid"""),
                     {"id": customer_id, "sid": shop_id}).mappings().first()
    if c is None:
        raise AppError(422, "invalid_data", "Please check the highlighted fields",
                       {"fields": [{"field": "customer_id", "code": "not_found",
                                    "message": "No customer with this id in your shop"}]})
    return dict(c)


def default_discount(conn, shop_id: int, customer: dict | None) -> Decimal:
    """The customer's own discount, else the shop default for the customer type (walk-in = regular)."""
    if customer and customer["discount_pct"] is not None:
        return Decimal(customer["discount_pct"])
    s = conn.execute(text("""SELECT default_discount_regular_pct, default_discount_shop_pct
                             FROM shops WHERE id = :sid"""), {"sid": shop_id}).mappings().one()
    is_shop = customer is not None and customer["customer_type"] == "shop"
    return Decimal(s["default_discount_shop_pct"] if is_shop else s["default_discount_regular_pct"])


def product_for_line(conn, shop_id: int, product_id: int) -> dict | None:
    r = conn.execute(text("""
        SELECT p.id, p.display_name, p.unit, p.item_type, p.retail_price, p.wholesale_price,
               p.tax_rate_pct, p.tax_on_retail_price, p.is_active,
               p.warranty_policy_id, w.general_months, w.part_warranties
        FROM products p LEFT JOIN warranty_policies w ON w.id = p.warranty_policy_id
        WHERE p.id = :pid AND p.shop_id = :sid"""), {"pid": product_id, "sid": shop_id}).mappings().first()
    return dict(r) if r else None


def price_line(conn, shop_id: int, customer: dict | None, *, product_id: int | None, text_said: str | None,
               quantity: int, unit_said: str | None, confidence: float | None, matcher_review: bool | None,
               discount_pct: float | None = None, picked_by_shopkeeper: bool = False) -> dict:
    """One bill line, ready to INSERT. The database adds brand/model, tax_amount and line_total."""
    product = product_for_line(conn, shop_id, product_id) if product_id is not None else None

    if product is None:
        # Unknown item: keep what the customer said, price 0, flagged. The shopkeeper picks the product later.
        return {"product_id": None, "description": (text_said or "Unknown item").strip()[:200] or "Unknown item",
                "unit": unit_said or "piece", "quantity": quantity, "unit_price": Decimal("0"), "retail_price": None,
                "tax_on_retail_price": True, "discount_pct": None, "discount_amount": Decimal("0"),
                "tax_rate_pct": Decimal("18"), "warranty_text": None,
                "match_confidence": confidence, "needs_review": True}

    review = False if picked_by_shopkeeper else (
        matcher_review if matcher_review is not None else (confidence is not None and confidence < REVIEW_BELOW))
    if not product["is_active"]:
        review = True                                    # an old model the shop has hidden: ask first

    # Units: convert only when it is exact; otherwise keep the number said and ask the shopkeeper.
    unit = product["unit"]
    if unit_said and unit_said != unit:
        if unit == "piece" and unit_said in UNIT_TO_PIECES:
            quantity = quantity * UNIT_TO_PIECES[unit_said]
        else:
            review = True

    retail = Decimal(product["retail_price"])
    if customer and customer["customer_type"] == "shop" and product["wholesale_price"] is not None:
        rate = Decimal(product["wholesale_price"])       # dealer rate; the dealer discount comes off it too
    else:
        rate = retail
    if discount_pct is not None:
        pct = Decimal(str(discount_pct))                 # the shopkeeper's own choice always wins
    else:
        pct = default_discount(conn, shop_id, customer)  # the customer's own, else the shop default for his type
    discount_amount = _round(Decimal(quantity) * rate * pct / 100)

    return {"product_id": product["id"], "description": product["display_name"], "unit": unit,
            "quantity": quantity, "unit_price": rate, "retail_price": retail,
            "tax_on_retail_price": product["tax_on_retail_price"], "discount_pct": pct,
            "discount_amount": discount_amount, "tax_rate_pct": Decimal(product["tax_rate_pct"]),
            "warranty_text": (warranty_text(product["general_months"], product["part_warranties"])
                              if product["warranty_policy_id"] else None),
            "match_confidence": 1.0 if picked_by_shopkeeper else confidence, "needs_review": review}


def insert_lines(conn, shop_id: int, bill_id: int, lines: list[dict]) -> None:
    for n, line in enumerate(lines, start=1):
        conn.execute(text("""
            INSERT INTO bill_items (shop_id, bill_id, line_no, product_id, description, unit, quantity, unit_price,
                                    retail_price, tax_on_retail_price, discount_pct, discount_amount, tax_rate_pct,
                                    warranty_text, match_confidence, needs_review)
            VALUES (:sid, :bid, :n, :product_id, :description, :unit, :quantity, :unit_price, :retail_price,
                    :tax_on_retail_price, :discount_pct, :discount_amount, :tax_rate_pct, :warranty_text,
                    :match_confidence, :needs_review)"""), {"sid": shop_id, "bid": bill_id, "n": n, **line})


# ------------------------------------------------------------------------------------------------
# Reading a bill: exactly the fields of the API list sample (bill_get.response)
# ------------------------------------------------------------------------------------------------
def bill_exists(conn, shop_id: int, bill_id: int) -> None:
    if conn.execute(text("SELECT 1 FROM bills WHERE id = :id AND shop_id = :sid"),
                    {"id": bill_id, "sid": shop_id}).first() is None:
        raise AppError(404, "not_found", "Bill not found")


def bill_detail(conn, shop_id: int, bill_id: int) -> dict:
    b = conn.execute(text("""
        SELECT b.*, ps.paid, ps.due, ps.payment_status, st.show_tax AS show_tax_final,
               s.name AS shop_name, s.city AS shop_city, s.address AS shop_address, s.phone AS shop_phone,
               c.name AS customer_name, c.phone AS customer_phone
        FROM bills b
        JOIN shops s ON s.id = b.shop_id
        JOIN bill_payment_status ps ON ps.bill_id = b.id
        JOIN bill_show_tax st ON st.bill_id = b.id
        LEFT JOIN customers c ON c.id = b.customer_id
        WHERE b.id = :id AND b.shop_id = :sid"""), {"id": bill_id, "sid": shop_id}).mappings().first()
    if b is None:
        raise AppError(404, "not_found", "Bill not found")

    lines = conn.execute(text("""
        SELECT i.*, COALESCE((SELECT array_agg(s.serial_no ORDER BY s.id) FROM bill_item_serials s
                              WHERE s.bill_item_id = i.id), '{}') AS serials
        FROM bill_items i WHERE i.bill_id = :id ORDER BY i.line_no"""), {"id": bill_id}).mappings().all()
    payments = conn.execute(text("""
        SELECT id, bill_id, customer_id, amount, method, reference, proof_media_id, status, received_at, checked_at
        FROM payments WHERE bill_id = :id AND shop_id = :sid ORDER BY received_at, id"""),
        {"id": bill_id, "sid": shop_id}).mappings().all()

    return {
        "id": b["id"], "bill_no": b["bill_no"], "status": b["status"], "payment_status": b["payment_status"],
        "is_delivered": b["delivered_at"] is not None,
        "shop": {"id": b["shop_id"], "name": b["shop_name"], "city": b["shop_city"], "address": b["shop_address"],
                 "phone": b["shop_phone"]},
        "customer": ({"id": b["customer_id"], "name": b["customer_name"], "phone": b["customer_phone"]}
                     if b["customer_id"] is not None else None),
        "order_id": b["order_id"], "change_count": b["change_count"],
        "lines": [{
            "line_no": i["line_no"], "product_id": i["product_id"], "brand": i["brand"], "model": i["model"],
            "serial_numbers": list(i["serials"]), "description": i["description"], "unit": i["unit"],
            "quantity": i["quantity"], "unit_price": money(i["unit_price"]), "retail_price": money(i["retail_price"]),
            "tax_on_retail_price": i["tax_on_retail_price"], "discount_pct": money(i["discount_pct"]),
            "discount_amount": money(i["discount_amount"]), "line_total": money(i["line_total"]),
            "tax_rate_pct": money(i["tax_rate_pct"]), "tax_amount": money(i["tax_amount"]),
            "warranty_text": i["warranty_text"], "match_confidence": money(i["match_confidence"]),
            "needs_review": i["needs_review"]} for i in lines],
        "subtotal": money(b["subtotal"]), "discount_total": money(b["discount_total"]), "total": money(b["total"]),
        "tax_included": money(b["tax_included"]), "show_tax": b["show_tax_final"],
        "payment_details": b["payment_details"],
        "paid": money(b["paid"]), "due": money(b["due"]),
        "payments": [{**dict(p), "amount": money(p["amount"])} for p in payments],
        "created_at": b["created_at"], "sent_at": b["sent_at"], "expires_at": b["expires_at"],
        "confirmed_at": b["confirmed_at"], "delivered_at": b["delivered_at"], "cancelled_at": b["cancelled_at"],
        "cancel_reason": b["cancel_reason"],
        "pdf_url": f"/api/v1/bills/{b['id']}/pdf",
    }


def bill_json(conn, shop_id: int, bill_id: int) -> dict:
    """The bill as plain JSON types (times as text), e.g. for Hannan's PDF code."""
    return jsonable_encoder(bill_detail(conn, shop_id, bill_id))
