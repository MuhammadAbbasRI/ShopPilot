"""
Checks electronics_catalogue.csv before it is loaded into the database (products CSV import).
Run from this folder:   py check_catalogue.py
Prints OK, or one FAIL line per problem with its row number (row 2 = first product, as in a spreadsheet).
Needs only Python, no extra packages.
"""

import csv
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

HERE = Path(__file__).parent

COLUMNS = ["category", "brand", "model", "variant", "display_name", "unit", "colour", "retail_price", "tax_rate_pct",
           "wholesale_price", "stock_qty", "low_stock_threshold", "track_serial", "aliases"]
UNITS = {"piece", "set", "pair", "box", "dozen", "metre", "job"}
# Categories already in the database seed. New ones come from new_categories.csv.
DB_CATEGORIES = {
    "Air Conditioner", "Refrigerator", "Deep Freezer", "Washing Machine", "LED TV", "Microwave Oven",
    "Water Dispenser", "Water Heater", "Room Heater", "Air Cooler", "Electric Fan", "Air Purifier", "Hood", "Hob",
    "Built-in Oven", "Dishwasher", "Small Appliance", "Accessory", "Service",
}
MIN_ROWS = 200

problems = []


def check(ok, text):
    if not ok:
        problems.append(text)


def money(value):
    try:
        d = Decimal(value)
    except InvalidOperation:
        return None
    return d if d == d.quantize(Decimal("0.01")) else None


with open(HERE / "new_categories.csv", encoding="utf-8", newline="") as f:
    new_categories = list(csv.DictReader(f))
for c in new_categories:
    check(c["name"] not in DB_CATEGORIES, f"new_categories.csv: '{c['name']}' is already in the database")
    check(c["default_unit"] in UNITS, f"new_categories.csv: '{c['name']}' has unknown unit '{c['default_unit']}'")
    check(c["track_serial_default"] in {"true", "false"}, f"new_categories.csv: '{c['name']}' track_serial_default must be true or false")
categories = DB_CATEGORIES | {c["name"] for c in new_categories}

raw = (HERE / "electronics_catalogue.csv").read_bytes()
check(not raw.startswith(b"\xef\xbb\xbf"), "electronics_catalogue.csv must be saved as UTF-8 without BOM")
with open(HERE / "electronics_catalogue.csv", encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f)
    check(reader.fieldnames == COLUMNS, f"columns must be exactly: {','.join(COLUMNS)}")
    rows = list(reader)

check(len(rows) >= MIN_ROWS, f"need at least {MIN_ROWS} products, found {len(rows)}")
keys, names, used_categories = {}, {}, set()

for n, r in enumerate(rows, start=2):
    if None in r or any(v is None for v in r.values()):
        problems.append(f"row {n}: wrong number of columns")
        continue
    for col, v in r.items():
        check(v == v.strip(), f"row {n}: {col} has a space at the start or end")
        check("  " not in v, f"row {n}: {col} has two spaces together")
    for col in ("category", "brand", "model", "display_name", "unit", "retail_price", "tax_rate_pct", "track_serial"):
        check(r[col] != "", f"row {n}: {col} is empty")

    check(r["category"] in categories, f"row {n}: unknown category '{r['category']}'")
    used_categories.add(r["category"])
    check(r["unit"] in UNITS, f"row {n}: unit must be one of {', '.join(sorted(UNITS))}")
    check(r["track_serial"] in {"true", "false"}, f"row {n}: track_serial must be true or false")

    price = money(r["retail_price"])
    check(price is not None and price > 0, f"row {n}: retail_price must be a number more than 0")
    tax = money(r["tax_rate_pct"])
    check(tax is not None and 0 <= tax <= 100, f"row {n}: tax_rate_pct must be 0 to 100")
    if r["wholesale_price"]:
        wp = money(r["wholesale_price"])
        check(wp is not None and wp > 0, f"row {n}: wholesale_price must be a number more than 0")
        if wp is not None and price is not None:
            check(wp <= price, f"row {n}: wholesale_price is more than retail_price")
    for col in ("stock_qty", "low_stock_threshold"):
        check(r[col] == "" or re.fullmatch(r"\d+", r[col]), f"row {n}: {col} must be blank or a whole number 0 or more")

    key = (r["brand"].lower(), r["model"].lower(), r["variant"].lower())
    check(key not in keys, f"row {n}: same brand + model + variant as row {keys.get(key)}")
    keys.setdefault(key, n)
    name = r["display_name"].lower()
    check(name not in names, f"row {n}: same display_name as row {names.get(name)}")
    names.setdefault(name, n)

    aliases = [a for a in r["aliases"].split("|")] if r["aliases"] else []
    check(len(aliases) >= 1, f"row {n}: add at least one alias (other name customers use)")
    lowered = [a.lower() for a in aliases]
    check(all(a.strip() for a in aliases), f"row {n}: empty alias (check the | separators)")
    check(len(lowered) == len(set(lowered)), f"row {n}: the same alias appears twice")
    check(name not in lowered, f"row {n}: an alias repeats the display_name")

unused = {c["name"] for c in new_categories} - used_categories
check(not unused, f"new categories with no products: {', '.join(sorted(unused))}")

if problems:
    for p in problems:
        print("FAIL", p)
    raise SystemExit(1)
print(f"OK  {len(rows)} products, {len(used_categories)} categories, {len({r['brand'] for r in rows})} brands")
