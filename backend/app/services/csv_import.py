"""CSV and contact-card uploads for products and customers.

The rules are written in the API list and in section 14.3 of the Word document:
- UTF-8, comma separated, first row = headers, exactly the lower-case names below, any order.
- A wrong or missing header: 422 invalid_csv, before any row is read.
- Row problems do NOT stop the upload: each bad row is skipped and listed in errors[]
  with its row number (the header is row 1) and the header name.
- dry_run=true checks everything and then undoes it, so nothing is saved.
"""
import csv
import io
import re
from datetime import date

from sqlalchemy import text

from ..errors import AppError
from ..util import normalize_phone

PRODUCT_REQUIRED = ["category", "model", "display_name", "retail_price"]
PRODUCT_OPTIONAL = ["brand", "variant", "unit", "colour", "tax_rate_pct", "tax_on_retail_price", "wholesale_price",
                    "stock_qty", "low_stock_threshold", "track_serial", "price_list_date", "price_source", "aliases"]
CUSTOMER_REQUIRED = ["name"]
CUSTOMER_OPTIONAL = ["customer_type", "business_name", "phone", "area", "discount_pct", "notes", "whatsapp_consent"]
UNITS = ("piece", "set", "pair", "box", "dozen", "metre", "job")
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0"}


class RowError(Exception):
    def __init__(self, column, message):
        self.column, self.message = column, message


# ------------------------------------------------------------------ reading the file
def read_csv(content: bytes, required: list[str], optional: list[str]) -> list[tuple[int, dict]]:
    try:
        textdata = content.decode("utf-8-sig")         # -sig also removes the mark Excel puts at the start
    except UnicodeDecodeError:
        raise AppError(422, "invalid_csv", "The file must be saved as CSV UTF-8",
                       {"missing_columns": [], "unknown_columns": []})
    reader = csv.DictReader(io.StringIO(textdata))
    headers = [h.strip() for h in (reader.fieldnames or [])]
    missing = [h for h in required if h not in headers]
    unknown = [h for h in headers if h not in required + optional]
    if not headers or missing or unknown:
        raise AppError(422, "invalid_csv", "The CSV headers are not right",
                       {"missing_columns": missing, "unknown_columns": unknown,
                        "required": required, "optional": optional})
    reader.fieldnames = headers
    rows = []
    for i, row in enumerate(reader, start=2):        # row 1 is the header
        if all((v or "").strip() == "" for v in row.values()):
            continue                                  # skip empty lines
        rows.append((i, {k: (v if v is not None else "") for k, v in row.items()}))
    return rows


def _number(row, col, *, positive=False, whole=False, default=None, low=None, high=None, label=None):
    raw = (row.get(col) or "").strip().replace(",", "")
    label = label or col
    if raw == "":
        return default
    try:
        v = int(raw) if whole else float(raw)
    except ValueError:
        raise RowError(col, f"{label} must be a {'whole ' if whole else ''}number")
    if positive and v <= 0:
        raise RowError(col, f"{label} must be more than 0")
    if low is not None and v < low:
        raise RowError(col, f"{label} must be {low} or more")
    if high is not None and v > high:
        raise RowError(col, f"{label} must be {high} or less")
    return v


def _yes_no(row, col, default):
    raw = (row.get(col) or "").strip().lower()
    if raw == "":
        return default
    if raw in YES:
        return True
    if raw in NO:
        return False
    raise RowError(col, "Use yes or no")


def _result(dry_run, total, errors):
    return {"dry_run": dry_run, "rows_total": total, "rows_ok": total - len({e["row"] for e in errors}),
            "rows_with_errors": len({e["row"] for e in errors}), "errors": errors}


def _run(conn, rows, handle_row, dry_run):
    """Each row is saved inside its own savepoint, so one bad row never spoils the others."""
    errors = []
    outer = conn.begin_nested()                 # dry run: undo everything at the end
    for row_no, row in rows:
        sp = conn.begin_nested()
        try:
            handle_row(row)
            sp.commit()
        except RowError as e:
            sp.rollback()
            errors.append({"row": row_no, "column": e.column, "message": e.message})
        except Exception as e:                  # a rule in the database refused the row
            sp.rollback()
            diag = getattr(getattr(e, "orig", None), "diag", None)
            msg = getattr(diag, "message_primary", None) or "The database refused this row"
            errors.append({"row": row_no, "column": None, "message": msg})
    if dry_run:
        outer.rollback()
    else:
        outer.commit()
    return _result(dry_run, len(rows), errors)


# ------------------------------------------------------------------ products
def import_products(conn, shop_id: int, user_id: int, content: bytes, dry_run: bool) -> dict:
    rows = read_csv(content, PRODUCT_REQUIRED, PRODUCT_OPTIONAL)
    categories = {r["name"].lower(): r for r in conn.execute(text(
        "SELECT id, name, default_unit, track_serial_default FROM categories")).mappings()}

    def handle(row):
        cat = categories.get((row.get("category") or "").strip().lower())
        if cat is None:
            raise RowError("category", f"Unknown category \"{(row.get('category') or '').strip()}\"")
        model = row.get("model") or ""
        if model.strip() == "":
            raise RowError("model", "Model is required")
        if model != model.rstrip():
            raise RowError("model", "Model has a space at the end")
        if model != model.lstrip():
            raise RowError("model", "Model has a space at the start")
        name = (row.get("display_name") or "").strip()
        if not name:
            raise RowError("display_name", "Display name is required")
        price = _number(row, "retail_price", positive=True, label="Price")
        if price is None:
            raise RowError("retail_price", "Price is required")
        unit = (row.get("unit") or "").strip().lower() or cat["default_unit"]
        if unit not in UNITS:
            raise RowError("unit", "Unit must be one of: " + ", ".join(UNITS))
        tax = _number(row, "tax_rate_pct", default=18, low=0, high=100, label="Tax rate")
        wholesale = _number(row, "wholesale_price", positive=True, label="Wholesale price")
        if wholesale is not None and wholesale > price:
            raise RowError("wholesale_price", "Wholesale price cannot be more than the retail price")
        stock = _number(row, "stock_qty", whole=True, low=0, label="Stock")
        low = _number(row, "low_stock_threshold", whole=True, low=0, label="Low-stock level")
        track = _yes_no(row, "track_serial", cat["track_serial_default"])
        tax_on_retail = _yes_no(row, "tax_on_retail_price", True)
        raw_date = (row.get("price_list_date") or "").strip()
        try:
            list_date = date.fromisoformat(raw_date) if raw_date else None
        except ValueError:
            raise RowError("price_list_date", "Date must look like 2026-12-01 (YYYY-MM-DD)")
        variant = (row.get("variant") or "").strip()
        aliases = [a.strip() for a in (row.get("aliases") or "").split("|") if a.strip()]
        item_type = "service" if cat["name"] == "Service" else "goods"     # e.g. AC installation
        if item_type == "service":
            if stock is not None:
                raise RowError("stock_qty", "A service has no stock; leave stock_qty empty")
            track = False
            tax_on_retail = _yes_no(row, "tax_on_retail_price", False)

        brand_id = None
        brand_name = (row.get("brand") or "").strip()
        if brand_name:
            brand_id = conn.execute(text("SELECT id FROM brands WHERE lower(name) = lower(:n)"), {"n": brand_name}).scalar()
            if brand_id is None:                    # brands are one shared list of names; add a new one
                brand_id = conn.execute(text("INSERT INTO brands (name) VALUES (:n) RETURNING id"), {"n": brand_name}).scalar_one()

        values = {"sid": shop_id, "cat": cat["id"], "brand": brand_id, "model": model, "variant": variant,
                  "name": name, "unit": unit, "colour": (row.get("colour") or "").strip() or None, "price": price,
                  "tax": tax, "tor": tax_on_retail, "wholesale": wholesale, "date": list_date,
                  "source": (row.get("price_source") or "").strip() or None, "low": low, "track": track,
                  "item_type": item_type}
        existing = conn.execute(text("""
            SELECT id, stock_qty FROM products WHERE shop_id = :sid AND brand_id IS NOT DISTINCT FROM :brand
              AND lower(model) = lower(:model) AND variant = :variant FOR UPDATE"""), values).mappings().first()
        if existing:
            # the same product again: update its details (a new price list), never its counted stock
            if stock is not None and existing["stock_qty"] is not None:
                raise RowError("stock_qty", "Stock already counted for this product; use a stock movement")
            pid = existing["id"]
            conn.execute(text("""
                UPDATE products SET category_id = :cat, display_name = :name, unit = :unit, colour = :colour,
                       retail_price = :price, tax_rate_pct = :tax, tax_on_retail_price = :tor, wholesale_price = :wholesale,
                       price_list_date = COALESCE(:date, price_list_date), price_source = COALESCE(:source, price_source),
                       low_stock_threshold = COALESCE(:low, low_stock_threshold), track_serial = :track
                WHERE id = :pid"""), {**values, "pid": pid})
        else:
            warranty = None
            if brand_id is not None:
                ids = conn.execute(text("SELECT id FROM warranty_policies WHERE brand_id = :b AND category_id = :c"),
                                   {"b": brand_id, "c": cat["id"]}).scalars().all()
                warranty = ids[0] if len(ids) == 1 else None
            pid = conn.execute(text("""
                INSERT INTO products (shop_id, category_id, brand_id, model, variant, display_name, unit, colour,
                                      retail_price, tax_rate_pct, tax_on_retail_price, wholesale_price, price_list_date,
                                      price_source, low_stock_threshold, track_serial, warranty_policy_id, item_type)
                VALUES (:sid, :cat, :brand, :model, :variant, :name, :unit, :colour, :price, :tax, :tor, :wholesale,
                        :date, :source, :low, :track, :warranty, :item_type) RETURNING id"""),
                {**values, "warranty": warranty}).scalar_one()
        for a in aliases:
            conn.execute(text("""INSERT INTO product_aliases (shop_id, product_id, alias) SELECT :sid, :pid, :a
                                 WHERE NOT EXISTS (SELECT 1 FROM product_aliases WHERE product_id = :pid AND lower(alias) = lower(:a))"""),
                         {"sid": shop_id, "pid": pid, "a": a})
        if stock is not None:                       # first count = an 'opening' movement, so it has a history
            conn.execute(text("""INSERT INTO stock_movements (shop_id, product_id, movement_type, quantity_change, reason, created_by_user_id)
                                 VALUES (:sid, :pid, 'opening', :q, 'Opening count from CSV upload', :u)"""),
                         {"sid": shop_id, "pid": pid, "q": stock, "u": user_id})

    return _run(conn, rows, handle, dry_run)


# ------------------------------------------------------------------ customers
def read_vcards(content: bytes) -> list[tuple[int, dict]]:
    """Contact cards (.vcf) shared on WhatsApp: take the name and the first phone number of each card."""
    textdata = content.decode("utf-8-sig", errors="replace")
    textdata = re.sub(r"\r?\n[ \t]", "", textdata)      # long lines are folded onto the next line
    cards, card = [], None
    for line in textdata.splitlines():
        upper = line.upper()
        if upper.startswith("BEGIN:VCARD"):
            card = {}
        elif upper.startswith("END:VCARD") and card is not None:
            cards.append(card); card = None
        elif card is not None and ":" in line:
            key, value = line.split(":", 1)
            key = key.split(";")[0].upper()
            if key == "FN" and value.strip():
                card["name"] = value.strip()
            elif key == "N" and "name" not in card:
                parts = [p.strip() for p in value.split(";")]
                card["name_from_n"] = " ".join(p for p in (parts[1:2] + parts[0:1]) if p)
            elif key == "TEL" and "phone" not in card:
                card["phone"] = value.strip()
    rows = []
    for i, c in enumerate(cards, start=1):            # row = card number in the file
        rows.append((i, {"name": c.get("name") or c.get("name_from_n", ""), "phone": c.get("phone", "")}))
    return rows


def import_customers(conn, shop_id: int, user_id: int, content: bytes, filename: str, dry_run: bool,
                     vcf_consent: bool) -> dict:
    is_vcf = (filename or "").lower().endswith(".vcf") or content.lstrip()[:11].upper() == b"BEGIN:VCARD"
    rows = read_vcards(content) if is_vcf else read_csv(content, CUSTOMER_REQUIRED, CUSTOMER_OPTIONAL)

    def handle(row):
        name = (row.get("name") or "").strip()
        if not name:
            raise RowError("name", "Name is required")
        ctype = (row.get("customer_type") or "").strip().lower() or "regular"
        if ctype not in ("regular", "shop"):
            raise RowError("customer_type", "Customer type must be regular or shop")
        try:
            phone = normalize_phone(row.get("phone"))
        except ValueError:
            raise RowError("phone", "Phone must look like +923001234567")
        if phone and conn.execute(text("SELECT 1 FROM customers WHERE shop_id = :sid AND phone = :p"),
                                  {"sid": shop_id, "p": phone}).first():
            raise RowError("phone", "This phone number is already a customer")
        discount = _number(row, "discount_pct", low=0, high=100, label="Discount")
        if is_vcf:
            consent = "opted_in" if vcf_consent else None
            method = "contact_card"
        else:
            c = _yes_no(row, "whatsapp_consent", None)
            consent = None if c is None else ("opted_in" if c else "opted_out")
            method = "dashboard"
        if consent and not phone:
            raise RowError("whatsapp_consent", "A customer needs a phone number before WhatsApp consent")
        cid = conn.execute(text("""
            INSERT INTO customers (shop_id, name, customer_type, business_name, phone, area, discount_pct, notes)
            VALUES (:sid, :name, :type, :business, :phone, :area, :discount, :notes) RETURNING id"""),
            {"sid": shop_id, "name": name, "type": ctype, "business": (row.get("business_name") or "").strip() or None,
             "phone": phone, "area": (row.get("area") or "").strip() or None, "discount": discount,
             "notes": (row.get("notes") or "").strip() or None}).scalar_one()
        if consent:
            conn.execute(text("""INSERT INTO whatsapp_consents (shop_id, customer_id, phone, status, method, recorded_by_user_id, note)
                                 VALUES (:sid, :cid, :p, :s, :m, :u, 'Uploaded file')"""),
                         {"sid": shop_id, "cid": cid, "p": phone, "s": consent, "m": method, "u": user_id})

    return _run(conn, rows, handle, dry_run)
