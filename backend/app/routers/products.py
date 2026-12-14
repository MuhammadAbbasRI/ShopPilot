"""Products (WBS: Products, Inventory list, Product forms).

Rules kept here and in the database:
- a shopkeeper only ever sees and changes products of their own shop;
- stock is never typed over: it changes only through stock movements;
- prices are numbers in rupees, tax included.
"""
import json
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..db import get_conn
from ..deps import CurrentUser, current_user
from ..errors import AppError, field_error
from ..services.csv_import import import_products
from ..util import money, page_info, warranty_text

router = APIRouter(tags=["Products"])

STOCK_STATUSES = {"ok", "low", "out", "unknown", "not_tracked"}
UNITS = ("piece", "set", "pair", "box", "dozen", "metre", "job")

SUMMARY_SQL = """
    SELECT p.id, p.display_name, p.model, p.variant, p.retail_price, p.stock_qty, s.stock_status,
           p.low_stock_threshold, p.unit, c.name AS category, b.name AS brand
    FROM products p
    JOIN categories c ON c.id = p.category_id
    LEFT JOIN brands b ON b.id = p.brand_id
    JOIN product_stock_status s ON s.product_id = p.id
"""


def summary(r) -> dict:
    d = dict(r)
    d["retail_price"] = money(d["retail_price"])
    return d


def product_summary(conn, shop_id: int, product_id: int) -> dict:
    r = conn.execute(text(SUMMARY_SQL + " WHERE p.shop_id = :sid AND p.id = :pid"),
                     {"sid": shop_id, "pid": product_id}).mappings().first()
    if r is None:
        raise AppError(404, "not_found", f"Product {product_id} not found")
    return summary(r)


def product_detail(conn, shop_id: int, product_id: int) -> dict:
    r = conn.execute(text("""
        SELECT p.*, c.name AS category_name, b.name AS brand_name, s.stock_status,
               w.general_months, w.part_warranties
        FROM products p
        JOIN categories c ON c.id = p.category_id
        LEFT JOIN brands b ON b.id = p.brand_id
        LEFT JOIN warranty_policies w ON w.id = p.warranty_policy_id
        JOIN product_stock_status s ON s.product_id = p.id
        WHERE p.shop_id = :sid AND p.id = :pid"""), {"sid": shop_id, "pid": product_id}).mappings().first()
    if r is None:                       # also when the product belongs to ANOTHER shop
        raise AppError(404, "not_found", f"Product {product_id} not found")
    aliases = conn.execute(text("SELECT alias FROM product_aliases WHERE product_id = :pid ORDER BY id"),
                           {"pid": product_id}).scalars().all()
    return {
        "id": r["id"], "category": {"id": r["category_id"], "name": r["category_name"]},
        "brand": None if r["brand_id"] is None else {"id": r["brand_id"], "name": r["brand_name"]},
        "model": r["model"], "variant": r["variant"], "display_name": r["display_name"],
        "item_type": r["item_type"], "unit": r["unit"], "colour": r["colour"], "specs": r["specs"],
        "retail_price": money(r["retail_price"]), "price_includes_tax": r["price_includes_tax"],
        "tax_rate_pct": money(r["tax_rate_pct"]), "tax_on_retail_price": r["tax_on_retail_price"],
        "wholesale_price": money(r["wholesale_price"]),
        "price_list_date": r["price_list_date"].isoformat() if r["price_list_date"] else None,
        "stock_qty": r["stock_qty"], "stock_status": r["stock_status"],
        "low_stock_threshold": r["low_stock_threshold"], "track_serial": r["track_serial"],
        "warranty_text": warranty_text(r["general_months"], r["part_warranties"]) if r["warranty_policy_id"] else None,
        "aliases": list(aliases), "is_active": r["is_active"],
        # cost_price and cost_sales_tax are PRIVATE: never sent by this API version
    }


def pick_warranty(conn, brand_id, category_id):
    """If the brand has exactly one warranty rule for this product type, use it."""
    if brand_id is None:
        return None
    ids = conn.execute(text("SELECT id FROM warranty_policies WHERE brand_id = :b AND category_id = :c"),
                       {"b": brand_id, "c": category_id}).scalars().all()
    return ids[0] if len(ids) == 1 else None


def save_aliases(conn, shop_id: int, product_id: int, aliases: list[str], replace: bool) -> None:
    if replace:
        conn.execute(text("DELETE FROM product_aliases WHERE product_id = :pid"), {"pid": product_id})
    for a in aliases:
        a = a.strip()
        if a:
            conn.execute(text("""
                INSERT INTO product_aliases (shop_id, product_id, alias)
                SELECT :sid, :pid, :a
                WHERE NOT EXISTS (SELECT 1 FROM product_aliases WHERE product_id = :pid AND lower(alias) = lower(:a))"""),
                {"sid": shop_id, "pid": product_id, "a": a})


# ------------------------------------------------------------------ list
@router.get("/products")
def list_products(search: str | None = None, category_id: int | None = None, brand_id: int | None = None,
                  stock_status: str | None = Query(None, description="One or more of ok, low, out, unknown, "
                                                   "not_tracked, separated by commas, e.g. low,out"),
                  is_active: bool = True, page: int = 1, page_size: int = 20,
                  user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    where = ["p.shop_id = :sid", "p.is_active = :active"]
    params = {"sid": user.shop_id, "active": is_active}
    order = "p.id"
    if search and search.strip():
        q = search.strip()
        params.update(q=q, like=f"%{q}%")
        # match the name, the model, or a name customers use (alias); also close spellings
        where.append("""(p.display_name ILIKE :like OR p.model ILIKE :like
                         OR EXISTS (SELECT 1 FROM product_aliases a WHERE a.product_id = p.id AND a.alias ILIKE :like)
                         OR word_similarity(:q, p.display_name) > 0.5)""")
        order = ("GREATEST(word_similarity(:q, p.display_name), word_similarity(:q, p.model), "
                 "COALESCE((SELECT max(word_similarity(:q, a.alias)) FROM product_aliases a WHERE a.product_id = p.id), 0)) DESC, p.id")
    if category_id is not None:
        where.append("p.category_id = :cat"); params["cat"] = category_id
    if brand_id is not None:
        where.append("p.brand_id = :brand"); params["brand"] = brand_id
    if stock_status:
        wanted = [s.strip() for s in stock_status.split(",") if s.strip()]
        bad = [s for s in wanted if s not in STOCK_STATUSES]
        if bad:
            raise field_error("stock_status", f"Unknown stock status {', '.join(bad)}. Use: ok, low, out, unknown, not_tracked",
                              "not_allowed")
        where.append("s.stock_status = ANY(:statuses)"); params["statuses"] = wanted
    limit, offset = page_info(page, page_size)
    w = " AND ".join(where)
    total = conn.execute(text(f"SELECT count(*) FROM products p JOIN product_stock_status s ON s.product_id = p.id "
                              f"WHERE {w}"), params).scalar_one()
    rows = conn.execute(text(f"{SUMMARY_SQL} WHERE {w} ORDER BY {order} LIMIT :limit OFFSET :offset"),
                        {**params, "limit": limit, "offset": offset}).mappings().all()
    return {"items": [summary(r) for r in rows], "page": max(1, page), "page_size": limit, "total": total}


@router.get("/products/{product_id}")
def get_product(product_id: int, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    return product_detail(conn, user.shop_id, product_id)


# ------------------------------------------------------------------ add / edit
class ProductIn(BaseModel):
    category_id: int
    brand_id: int | None = None
    model: str = Field(min_length=1, max_length=80)
    variant: str = Field(default="", max_length=80)
    display_name: str = Field(min_length=1, max_length=200)
    item_type: Literal["goods", "service"] = "goods"
    unit: Literal[UNITS] | None = None          # empty = the category's normal unit
    colour: str | None = Field(default=None, max_length=40)
    specs: dict = Field(default_factory=dict)
    retail_price: float = Field(gt=0)
    price_includes_tax: bool = True
    tax_rate_pct: float = Field(default=18, ge=0, le=100)
    tax_on_retail_price: bool | None = None     # empty = yes for goods, no for services
    wholesale_price: float | None = Field(default=None, gt=0)
    price_list_date: date | None = None
    price_source: str | None = Field(default=None, max_length=200)
    low_stock_threshold: int | None = Field(default=None, ge=0)
    track_serial: bool | None = None            # empty = the category's normal setting
    warranty_policy_id: int | None = None       # empty = the brand's only rule for this type, if there is one
    aliases: list[str] = Field(default_factory=list)


@router.post("/products", status_code=201)
def create_product(body: ProductIn, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    cat = conn.execute(text("SELECT id, default_unit, track_serial_default FROM categories WHERE id = :id"),
                       {"id": body.category_id}).mappings().first()
    if cat is None:
        raise field_error("category_id", "Unknown category", "not_found")
    if body.brand_id is not None and conn.execute(text("SELECT 1 FROM brands WHERE id = :id"), {"id": body.brand_id}).first() is None:
        raise field_error("brand_id", "Unknown brand", "not_found")
    if body.model != body.model.strip():
        raise field_error("model", "Model has a space at the start or end", "invalid_format")
    dup = conn.execute(text("""SELECT id FROM products WHERE shop_id = :sid AND brand_id IS NOT DISTINCT FROM :b
                               AND lower(model) = lower(:m) AND variant = :v"""),
                       {"sid": user.shop_id, "b": body.brand_id, "m": body.model, "v": body.variant.strip()}).scalar()
    if dup:
        raise AppError(409, "product_exists", "This brand, model and variant is already in your catalogue",
                       {"product_id": dup})
    is_service = body.item_type == "service"
    params = body.model_dump()
    params.update(
        sid=user.shop_id, variant=body.variant.strip(),
        unit=body.unit or ("job" if is_service else cat["default_unit"]),
        specs=json.dumps(body.specs),
        tax_on_retail_price=(not is_service) if body.tax_on_retail_price is None else body.tax_on_retail_price,
        track_serial=False if is_service else (cat["track_serial_default"] if body.track_serial is None else body.track_serial),
        warranty_policy_id=body.warranty_policy_id or pick_warranty(conn, body.brand_id, body.category_id),
    )
    pid = conn.execute(text("""
        INSERT INTO products (shop_id, category_id, brand_id, model, variant, display_name, item_type, unit, colour,
                              specs, retail_price, price_includes_tax, tax_rate_pct, tax_on_retail_price, wholesale_price,
                              price_list_date, price_source, low_stock_threshold, track_serial, warranty_policy_id)
        VALUES (:sid, :category_id, :brand_id, :model, :variant, :display_name, :item_type, :unit, :colour,
                CAST(:specs AS jsonb), :retail_price, :price_includes_tax, :tax_rate_pct, :tax_on_retail_price,
                :wholesale_price, :price_list_date, :price_source, :low_stock_threshold, :track_serial, :warranty_policy_id)
        RETURNING id"""), params).scalar_one()
    save_aliases(conn, user.shop_id, pid, body.aliases, replace=False)
    return product_detail(conn, user.shop_id, pid)


class ProductPatch(BaseModel):
    category_id: int | None = None
    brand_id: int | None = None
    model: str | None = Field(default=None, min_length=1, max_length=80)
    variant: str | None = Field(default=None, max_length=80)
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    unit: Literal[UNITS] | None = None
    colour: str | None = Field(default=None, max_length=40)
    specs: dict | None = None
    retail_price: float | None = Field(default=None, gt=0)
    tax_rate_pct: float | None = Field(default=None, ge=0, le=100)
    tax_on_retail_price: bool | None = None
    wholesale_price: float | None = Field(default=None, gt=0)
    price_list_date: date | None = None
    price_source: str | None = Field(default=None, max_length=200)
    low_stock_threshold: int | None = Field(default=None, ge=0)
    track_serial: bool | None = None
    warranty_policy_id: int | None = None
    is_active: bool | None = None
    aliases: list[str] | None = None            # the full new list (replaces the old one)
    stock_qty: int | None = None                # NOT allowed: only here to give a clear message


NOT_EMPTY = {"category_id", "model", "variant", "display_name", "unit", "specs", "retail_price", "tax_rate_pct",
             "tax_on_retail_price", "track_serial", "is_active", "aliases"}


@router.patch("/products/{product_id}")
def patch_product(product_id: int, body: ProductPatch, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    changes = body.model_dump(exclude_unset=True)
    if "stock_qty" in changes:
        raise field_error("stock_qty", "Stock cannot be changed here; use a stock movement "
                          "(POST /products/{product_id}/stock-movements)", "not_allowed")
    for k in NOT_EMPTY & changes.keys():
        if changes[k] is None:
            raise field_error(k, f"{k} cannot be empty", "required")
    old = conn.execute(text("SELECT retail_price, price_list_date FROM products WHERE shop_id = :sid AND id = :pid FOR UPDATE"),
                       {"sid": user.shop_id, "pid": product_id}).mappings().first()
    if old is None:
        raise AppError(404, "not_found", f"Product {product_id} not found")
    if "model" in changes and changes["model"] != changes["model"].strip():
        raise field_error("model", "Model has a space at the start or end", "invalid_format")
    aliases = changes.pop("aliases", None)
    if changes:
        params = {"sid": user.shop_id, "pid": product_id}
        sets = []
        for k, v in changes.items():
            if k == "specs":
                sets.append("specs = CAST(:specs AS jsonb)"); params[k] = json.dumps(v)
            else:
                sets.append(f"{k} = :{k}"); params[k] = v.strip() if k == "variant" else v
        conn.execute(text(f"UPDATE products SET {', '.join(sets)} WHERE shop_id = :sid AND id = :pid"), params)
        # keep the old price in the price history, so reports know what it cost before
        if "retail_price" in changes and float(old["retail_price"]) != float(changes["retail_price"]):
            conn.execute(text("""INSERT INTO product_price_history (shop_id, product_id, retail_price, price_list_date, changed_by_user_id)
                                 VALUES (:sid, :pid, :p, :d, :u)"""),
                         {"sid": user.shop_id, "pid": product_id, "p": old["retail_price"],
                          "d": old["price_list_date"], "u": user.user_id})
    if aliases is not None:
        save_aliases(conn, user.shop_id, product_id, aliases, replace=True)
    return product_detail(conn, user.shop_id, product_id)


# ------------------------------------------------------------------ CSV upload
@router.post("/products/import")
async def products_import(file: UploadFile = File(...), dry_run: bool = False,
                          user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    content = await file.read()
    return import_products(conn, user.shop_id, user.user_id, content, dry_run)


# ------------------------------------------------------------------ stock
@router.get("/products/{product_id}/stock-movements")
def stock_movements(product_id: int, page: int = 1, page_size: int = 20,
                    user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    product_summary(conn, user.shop_id, product_id)        # 404 if not in this shop
    rows = conn.execute(text("""
        SELECT m.id, m.movement_type, m.quantity_change, m.reason, b.bill_no, m.created_at
        FROM stock_movements m
        LEFT JOIN bill_items bi ON bi.id = m.bill_item_id
        LEFT JOIN bills b ON b.id = bi.bill_id
        WHERE m.shop_id = :sid AND m.product_id = :pid
        ORDER BY m.created_at, m.id"""), {"sid": user.shop_id, "pid": product_id}).mappings().all()
    items, running = [], None
    for r in rows:                                   # stock after each movement; unknown until first count
        if r["movement_type"] == "opening":
            running = r["quantity_change"]
        elif running is not None:
            running += r["quantity_change"]
        items.append({**dict(r), "stock_after": running})
    limit, offset = page_info(page, page_size)
    return {"items": items[offset:offset + limit], "page": max(1, page), "page_size": limit, "total": len(items)}


class StockIn(BaseModel):
    movement_type: Literal["opening", "purchase", "damaged", "purchase_return", "adjustment"]
    quantity_change: int = Field(description="opening: the counted number (0 or more); purchase: more than 0; "
                                             "damaged and purchase_return: less than 0; adjustment: not 0")
    reason: str | None = Field(default=None, max_length=300)


@router.post("/products/{product_id}/stock-movements", status_code=201)
def add_stock_movement(product_id: int, body: StockIn, user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    product_summary(conn, user.shop_id, product_id)        # 404 if not in this shop
    ok = {"opening": body.quantity_change >= 0, "purchase": body.quantity_change > 0,
          "damaged": body.quantity_change < 0, "purchase_return": body.quantity_change < 0,
          "adjustment": body.quantity_change != 0}[body.movement_type]
    if not ok:
        raise field_error("quantity_change", {
            "opening": "An opening count must be 0 or more", "purchase": "A purchase must add stock (more than 0)",
            "damaged": "Damaged stock must be a minus number, e.g. -1",
            "purchase_return": "Goods sent back must be a minus number, e.g. -1",
            "adjustment": "An adjustment cannot be 0"}[body.movement_type], "wrong_sign")
    # The database trigger refuses: a second opening count, an adjustment before any count, stock on a service.
    m = conn.execute(text("""
        INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change, reason, created_by_user_id)
        VALUES (:sid, :pid, :t, :q, :r, :u)
        RETURNING id, movement_type, quantity_change, reason, created_at"""),
        {"sid": user.shop_id, "pid": product_id, "t": body.movement_type, "q": body.quantity_change,
         "r": body.reason, "u": user.user_id}).mappings().one()
    product = product_summary(conn, user.shop_id, product_id)
    return {"movement": {**dict(m), "stock_after": product["stock_qty"]}, "product": product}


@router.get("/alerts/low-stock")
def low_stock(user: CurrentUser = Depends(current_user), conn=Depends(get_conn)):
    rows = conn.execute(text(SUMMARY_SQL + """
        WHERE p.shop_id = :sid AND p.is_active AND s.stock_status IN ('low', 'out', 'unknown')
        ORDER BY CASE s.stock_status WHEN 'low' THEN 1 WHEN 'out' THEN 2 ELSE 3 END, p.id"""),
        {"sid": user.shop_id}).mappings().all()
    items = [summary(r) for r in rows]
    counts = {k: sum(1 for i in items if i["stock_status"] == k) for k in ("low", "out", "unknown")}
    return {"items": items, "counts": counts}
