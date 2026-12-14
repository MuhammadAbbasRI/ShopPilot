"""GET /shop and PATCH /shop: the logged-in user's own shop and its settings."""
import json
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import field_error
from ..util import money, normalize_phone

router = APIRouter(tags=["Shop"])

SHOP_COLUMNS = ("id, name, city, address, phone, plan, monthly_bill_limit, default_discount_regular_pct, "
                "default_discount_shop_pct, invoice_expiry_hours, next_bill_no, monthly_message_budget_pkr, "
                "weekly_summary_enabled, show_tax_on_bill, claims_input_tax, payment_details, is_demo")


def shop_dict(conn, shop_id: int) -> dict:
    r = conn.execute(text(f"SELECT {SHOP_COLUMNS} FROM shops WHERE id = :id"), {"id": shop_id}).mappings().one()
    d = dict(r)
    for k in ("default_discount_regular_pct", "default_discount_shop_pct", "monthly_message_budget_pkr"):
        d[k] = money(d[k])
    return d


class PaymentDetail(BaseModel):
    method: Literal["bank_transfer", "jazzcash", "easypaisa"]
    account_title: str = Field(min_length=1, max_length=100)
    account_number: str = Field(min_length=1, max_length=50)
    bank_name: str | None = Field(default=None, max_length=100)


class ShopPatch(BaseModel):
    """Only these settings can be changed by the shopkeeper. Plan and bill numbers cannot."""
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=300)
    phone: str | None = None
    default_discount_regular_pct: float | None = Field(default=None, ge=0, le=100)
    default_discount_shop_pct: float | None = Field(default=None, ge=0, le=100)
    invoice_expiry_hours: int | None = Field(default=None, ge=1, le=720)
    monthly_message_budget_pkr: float | None = Field(default=None, ge=0)
    weekly_summary_enabled: bool | None = None
    show_tax_on_bill: bool | None = None
    claims_input_tax: bool | None = None
    payment_details: list[PaymentDetail] | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v):
        return normalize_phone(v) if v is not None else v


@router.get("/shop")
def get_shop(user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    return shop_dict(conn, user.shop_id)


@router.patch("/shop")
def patch_shop(body: ShopPatch, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise field_error("name", "Shop name cannot be empty", "required")
    for k in ("show_tax_on_bill", "claims_input_tax", "weekly_summary_enabled", "invoice_expiry_hours",
              "default_discount_regular_pct", "default_discount_shop_pct", "payment_details"):
        if k in changes and changes[k] is None:
            raise field_error(k, f"{k} cannot be empty", "required")
    if changes:
        sets, params = [], {"id": user.shop_id}
        for k, v in changes.items():                       # column names come from the model, not the user
            if k == "payment_details":
                sets.append("payment_details = CAST(:payment_details AS jsonb)")
                params[k] = json.dumps(v)
            else:
                sets.append(f"{k} = :{k}")
                params[k] = v
        conn.execute(text(f"UPDATE shops SET {', '.join(sets)} WHERE id = :id"), params)
    return shop_dict(conn, user.shop_id)
