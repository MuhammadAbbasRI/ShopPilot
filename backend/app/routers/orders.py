"""POST /orders and POST /orders/{order_id}/draft-bill  (WBS Week 3: Draft bill, Ali)

How the parts fit (WBS "new flow"):
  1. Sarab's bot gets the forwarded order (text, or voice turned into text by Abbas) -> POST /orders
  2. Abbas's Parser reads it, his Product matcher finds product ids and his Customer finder the customer
  3. The bot (or Abbas's code) -> POST /orders/{id}/draft-bill  -> a draft bill with prices and totals
  4. Unknown or unsure items come back with needs_review = true: the shopkeeper picks the product
     (PATCH /bills/{id}), then the bot sends the invoice (POST /bills/{id}/send).

The items may come in EITHER shape:
  - the API list shape:      {"product_id": 8, "text": "...", "quantity": 1, "match_confidence": 0.91}
  - Abbas's MatchedItem:     {"item": {"text": "...", "quantity": 2, "unit": "dozen", ...},
                              "product_id": 8, "match_confidence": 0.91, "needs_review": false}
"""
import json
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import AppError
from ..services import billing

router = APIRouter(tags=["Orders and bills"])

Unit = Literal["piece", "set", "pair", "box", "dozen", "metre", "job"]
SOURCE_TO_MESSAGE_TYPE = {"whatsapp_text": "text", "whatsapp_voice": "audio"}


# ------------------------------------------------------------------------------------------------
# POST /orders
# ------------------------------------------------------------------------------------------------
class OrderIn(BaseModel):
    source: Literal["whatsapp_text", "whatsapp_voice", "counter", "dashboard"]
    order_text: str = Field(min_length=1, max_length=4000)
    customer_name_typed: str | None = Field(default=None, max_length=120)
    customer_id: int | None = None
    wa_message_id: str | None = Field(default=None, max_length=200)   # WhatsApp's id: a repeat is refused (409)
    from_phone: str | None = Field(default=None, max_length=20)        # who sent it (for the message log)
    parsed: dict | None = None                                          # Abbas's ParsedMessage, if already read

    @field_validator("order_text")
    @classmethod
    def _not_blank(cls, v):
        if not v.strip():
            raise ValueError("Order text cannot be empty")
        return v.strip()

    @field_validator("parsed")
    @classmethod
    def _parsed_shape(cls, v):
        if v is not None and v.get("intent") not in ("order", "khata_query", "stock_query", "mark_delivered", "unknown"):
            raise ValueError("parsed must be the Parser's answer (with an intent)")
        return v


def order_out(r) -> dict:
    return {"id": r["id"], "source": r["source"], "customer_name_typed": r["customer_name_typed"],
            "customer_id": r["customer_id"], "order_text": r["order_text"], "parse_status": r["parse_status"],
            "status": r["status"], "created_at": r["created_at"]}


@router.post("/orders", status_code=201, summary="Save an incoming order")
def create_order(body: OrderIn, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    if body.customer_id is not None:
        billing.customer_for_bill(conn, user.shop_id, body.customer_id)     # 422 if not in this shop

    message_id = None
    if body.wa_message_id:
        # One WhatsApp message = one order, even if Meta sends the webhook twice.
        try:
            with conn.begin_nested():
                message_id = conn.execute(text("""
                    INSERT INTO message_log (shop_id, direction, wa_message_id, counterpart_phone, message_type, status)
                    VALUES (:sid, 'in', :wa, :phone, :mtype, 'received') RETURNING id"""),
                    {"sid": user.shop_id, "wa": body.wa_message_id, "phone": body.from_phone or "unknown",
                     "mtype": SOURCE_TO_MESSAGE_TYPE.get(body.source, "other")}).scalar_one()
        except IntegrityError:
            # Already logged (by the bot, or a repeated webhook). Refuse only if it already made an order.
            row = conn.execute(text("""
                SELECT m.id, m.shop_id, o.id AS order_id FROM message_log m
                LEFT JOIN orders o ON o.message_id = m.id
                WHERE m.wa_message_id = :wa"""), {"wa": body.wa_message_id}).mappings().first()
            if row["order_id"] is not None or (row["shop_id"] not in (None, user.shop_id)):
                raise AppError(409, "duplicate_message", "This WhatsApp message was already saved as an order",
                               {"order_id": row["order_id"] if row["shop_id"] == user.shop_id else None})
            message_id = row["id"]

    parse_status = "pending"
    if body.parsed is not None:
        parse_status = "parsed" if body.parsed.get("intent") == "order" and body.parsed.get("items") else "needs_review"

    r = conn.execute(text("""
        INSERT INTO orders (shop_id, source, message_id, created_by_user_id, customer_name_typed, customer_id,
                            order_text, parsed, parse_status)
        VALUES (:sid, :source, :mid, :uid, :typed, :cid, :order_text, CAST(:parsed AS jsonb), :ps)
        RETURNING *"""),
        {"sid": user.shop_id, "source": body.source, "mid": message_id, "uid": user.user_id,
         "typed": body.customer_name_typed, "cid": body.customer_id, "order_text": body.order_text,
         "parsed": None if body.parsed is None else json.dumps(body.parsed), "ps": parse_status},
    ).mappings().one()
    return order_out(r)


# ------------------------------------------------------------------------------------------------
# POST /orders/{order_id}/draft-bill
# ------------------------------------------------------------------------------------------------
class DraftItemIn(BaseModel):
    product_id: int | None = None
    text: str | None = Field(default=None, max_length=200)
    quantity: int = Field(default=1, ge=1, le=100000)
    unit: Unit | None = None
    match_confidence: float | None = Field(default=None, ge=0, le=1)
    needs_review: bool | None = None
    item: dict | None = None            # Abbas's MatchedItem keeps the said item inside "item"

    @model_validator(mode="after")
    def _from_matched_item(self):
        if self.item is not None:          # copy text, quantity and unit out of Abbas's nested item
            if self.text is None:
                self.text = self.item.get("text")
            if "quantity" in self.item and self.item["quantity"] is not None:
                q = self.item["quantity"]
                if not isinstance(q, int) or q < 1:
                    raise ValueError("item.quantity must be a whole number, 1 or more")
                self.quantity = q
            if self.unit is None and self.item.get("unit") is not None:
                if self.item["unit"] not in ("piece", "set", "pair", "box", "dozen", "metre", "job"):
                    raise ValueError("item.unit is not a known unit")
                self.unit = self.item["unit"]
        if self.product_id is None and not (self.text and self.text.strip()):
            raise ValueError("An item needs a product_id or the text the customer wrote")
        return self


class DraftBillIn(BaseModel):
    customer_id: int | None = None      # empty = the order's customer, or a walk-in sale (no khata)
    items: list[DraftItemIn] = Field(min_length=1, max_length=50)


@router.post("/orders/{order_id}/draft-bill", status_code=201, summary="Turn the matched order into a draft bill")
def draft_bill(order_id: int, body: DraftBillIn, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    order = conn.execute(text("SELECT * FROM orders WHERE id = :id AND shop_id = :sid FOR UPDATE"),
                         {"id": order_id, "sid": user.shop_id}).mappings().first()
    if order is None:
        raise AppError(404, "not_found", "Order not found")
    if order["status"] == "cancelled":
        raise AppError(409, "order_cancelled", "This order was cancelled")
    live = conn.execute(text("""SELECT id FROM bills WHERE order_id = :id AND shop_id = :sid
                                AND status IN ('draft', 'sent', 'confirmed') ORDER BY id LIMIT 1"""),
                        {"id": order_id, "sid": user.shop_id}).scalar()
    if live is not None:
        raise AppError(409, "order_already_billed", "This order already has a bill", {"bill_id": live})

    customer_id = body.customer_id if body.customer_id is not None else order["customer_id"]
    customer = billing.customer_for_bill(conn, user.shop_id, customer_id)

    lines = []
    for n, it in enumerate(body.items):
        if it.product_id is not None and billing.product_for_line(conn, user.shop_id, it.product_id) is None:
            raise AppError(422, "invalid_data", "Please check the highlighted fields",
                           {"fields": [{"field": f"items[{n}].product_id", "code": "not_found",
                                        "message": "No product with this id in your shop"}]})
        lines.append(billing.price_line(conn, user.shop_id, customer, product_id=it.product_id,
                                        text_said=it.text, quantity=it.quantity, unit_said=it.unit,
                                        confidence=it.match_confidence, matcher_review=it.needs_review))

    bill_id = conn.execute(text("""
        INSERT INTO bills (shop_id, order_id, customer_id, created_by_user_id)
        VALUES (:sid, :oid, :cid, :uid) RETURNING id"""),
        {"sid": user.shop_id, "oid": order_id, "cid": customer_id, "uid": user.user_id}).scalar_one()
    billing.insert_lines(conn, user.shop_id, bill_id, lines)

    needs_review = any(line["needs_review"] for line in lines)
    conn.execute(text("""UPDATE orders SET status = 'billed', customer_id = :cid,
                                parse_status = CASE WHEN :nr THEN 'needs_review' ELSE 'parsed' END
                         WHERE id = :id"""), {"cid": customer_id, "nr": needs_review, "id": order_id})
    return billing.bill_detail(conn, user.shop_id, bill_id)
