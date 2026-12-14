"""Customers (WBS: Customers, Customers and khata, Customer finder).

- A customer's balance is NEVER stored: it is worked out from the khata (view customer_balances).
- WhatsApp consent is optional when a customer is added. Without "opted_in", the database
  refuses to send them bills or reminders on WhatsApp.
- There is no CNIC field, on purpose.
"""
from typing import Literal

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import AppError, field_error
from ..services.csv_import import import_customers
from ..util import money, normalize_phone, page_info

router = APIRouter(tags=["Customers"])

LIST_SQL = """
    SELECT c.id, c.name, c.customer_type, c.business_name, c.phone, c.area, c.discount_pct, c.credit_limit,
           c.notes, c.is_active, COALESCE(b.balance, 0) AS balance, COALESCE(cn.status, 'not_recorded') AS consent_status
    FROM customers c
    LEFT JOIN customer_balances b ON b.customer_id = c.id
    LEFT JOIN customer_consent_now cn ON cn.customer_id = c.id
"""


def row_out(r) -> dict:
    d = dict(r)
    for k in ("discount_pct", "credit_limit", "balance"):
        d[k] = money(d[k])
    return d


def customer_detail(conn, shop_id: int, customer_id: int) -> dict:
    r = conn.execute(text(LIST_SQL + " WHERE c.shop_id = :sid AND c.id = :cid"),
                     {"sid": shop_id, "cid": customer_id}).mappings().first()
    if r is None:                       # also when the customer belongs to ANOTHER shop
        raise AppError(404, "not_found", f"Customer {customer_id} not found")
    d = row_out(r)
    consent = conn.execute(text("""SELECT status, method, recorded_at FROM customer_consent_now WHERE customer_id = :cid"""),
                           {"cid": customer_id}).mappings().first()
    d["consent"] = dict(consent) if consent else None
    shop = conn.execute(text("SELECT default_discount_regular_pct, default_discount_shop_pct FROM shops WHERE id = :sid"),
                        {"sid": shop_id}).mappings().one()
    default = shop["default_discount_shop_pct"] if d["customer_type"] == "shop" else shop["default_discount_regular_pct"]
    d["default_discount_pct"] = d["discount_pct"] if d["discount_pct"] is not None else money(default)
    return d


def check_phone_free(conn, shop_id: int, phone: str | None, except_id: int | None = None) -> None:
    if phone is None:
        return
    other = conn.execute(text("SELECT id FROM customers WHERE shop_id = :sid AND phone = :p AND id IS DISTINCT FROM :x"),
                         {"sid": shop_id, "p": phone, "x": except_id}).scalar()
    if other:
        raise AppError(409, "customer_exists", "This phone number is already a customer", {"customer_id": other})


class ConsentIn(BaseModel):
    status: Literal["opted_in", "opted_out"]
    method: Literal["contact_card", "dashboard", "whatsapp_reply", "in_person"]
    note: str | None = Field(default=None, max_length=300)


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    customer_type: Literal["regular", "shop"] = "regular"
    business_name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, description="Any common form; saved as +923001234567")
    area: str | None = Field(default=None, max_length=120)
    discount_pct: float | None = Field(default=None, ge=0, le=100)
    credit_limit: float | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=500)
    consent: ConsentIn | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return normalize_phone(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if not v.strip():
            raise ValueError("Name cannot be empty")
        return v.strip()


@router.get("/customers")
def list_customers(search: str | None = None, customer_type: Literal["regular", "shop"] | None = None,
                   has_balance: bool | None = None, page: int = 1, page_size: int = 20,
                   user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    where, params = ["c.shop_id = :sid", "c.is_active"], {"sid": user.shop_id}
    if search and search.strip():
        where.append("(c.name ILIKE :like OR c.business_name ILIKE :like OR c.phone LIKE :like OR c.area ILIKE :like)")
        params["like"] = f"%{search.strip()}%"
    if customer_type:
        where.append("c.customer_type = :t"); params["t"] = customer_type
    if has_balance is not None:
        where.append("COALESCE(b.balance, 0) > 0" if has_balance else "COALESCE(b.balance, 0) <= 0")
    w = " AND ".join(where)
    limit, offset = page_info(page, page_size)
    total = conn.execute(text(f"SELECT count(*) FROM customers c LEFT JOIN customer_balances b ON b.customer_id = c.id "
                              f"WHERE {w}"), params).scalar_one()
    rows = conn.execute(text(f"{LIST_SQL} WHERE {w} ORDER BY c.id LIMIT :limit OFFSET :offset"),
                        {**params, "limit": limit, "offset": offset}).mappings().all()
    return {"items": [row_out(r) for r in rows], "page": max(1, page), "page_size": limit, "total": total}


@router.post("/customers", status_code=201)
def create_customer(body: CustomerIn, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    if body.consent and not body.phone:
        raise field_error("consent", "A customer needs a phone number before WhatsApp consent", "phone_needed")
    check_phone_free(conn, user.shop_id, body.phone)
    cid = conn.execute(text("""
        INSERT INTO customers (shop_id, name, customer_type, business_name, phone, area, discount_pct, credit_limit, notes)
        VALUES (:sid, :name, :customer_type, :business_name, :phone, :area, :discount_pct, :credit_limit, :notes)
        RETURNING id"""), {"sid": user.shop_id, **body.model_dump(exclude={"consent"})}).scalar_one()
    if body.consent:
        conn.execute(text("""INSERT INTO whatsapp_consents (shop_id, customer_id, phone, status, method, recorded_by_user_id, note)
                             VALUES (:sid, :cid, :p, :s, :m, :u, :n)"""),
                     {"sid": user.shop_id, "cid": cid, "p": body.phone, "s": body.consent.status,
                      "m": body.consent.method, "u": user.user_id, "n": body.consent.note})
    return customer_detail(conn, user.shop_id, cid)


@router.post("/customers/import")
async def customers_import(file: UploadFile = File(...), dry_run: bool = False, consent: bool = False,
                           user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    content = await file.read()
    return import_customers(conn, user.shop_id, user.user_id, content, file.filename, dry_run, consent)


@router.get("/customers/{customer_id}")
def get_customer(customer_id: int, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    return customer_detail(conn, user.shop_id, customer_id)


class CustomerPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    customer_type: Literal["regular", "shop"] | None = None
    business_name: str | None = Field(default=None, max_length=120)
    phone: str | None = None
    area: str | None = Field(default=None, max_length=120)
    discount_pct: float | None = Field(default=None, ge=0, le=100)
    credit_limit: float | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return normalize_phone(v)


@router.patch("/customers/{customer_id}")
def patch_customer(customer_id: int, body: CustomerPatch, user: CurrentUser = Depends(current_user),
                   conn=Depends(get_conn)):
    customer_detail(conn, user.shop_id, customer_id)          # 404 if not in this shop
    changes = body.model_dump(exclude_unset=True)
    for k in ("name", "customer_type", "is_active"):
        if k in changes and changes[k] is None:
            raise field_error(k, f"{k} cannot be empty", "required")
    if "phone" in changes:
        check_phone_free(conn, user.shop_id, changes["phone"], except_id=customer_id)
    if changes:
        sets = ", ".join(f"{k} = :{k}" for k in changes)       # column names come from the model, not the user
        conn.execute(text(f"UPDATE customers SET {sets} WHERE shop_id = :sid AND id = :cid"),
                     {**changes, "sid": user.shop_id, "cid": customer_id})
    return customer_detail(conn, user.shop_id, customer_id)


@router.post("/customers/{customer_id}/consents", status_code=201)
def add_consent(customer_id: int, body: ConsentIn, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    c = customer_detail(conn, user.shop_id, customer_id)
    if not c["phone"]:
        raise field_error("phone", "Add the customer's phone number first", "phone_needed")
    r = conn.execute(text("""
        INSERT INTO whatsapp_consents (shop_id, customer_id, phone, status, method, recorded_by_user_id, note)
        VALUES (:sid, :cid, :p, :s, :m, :u, :n) RETURNING customer_id, phone, status, method, recorded_at"""),
        {"sid": user.shop_id, "cid": customer_id, "p": c["phone"], "s": body.status, "m": body.method,
         "u": user.user_id, "n": body.note}).mappings().one()
    return dict(r)
