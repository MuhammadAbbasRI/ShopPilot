"""
Checks test_orders.json against the parser format (ai/parser_schema.py), the catalogue and test_customers.csv.
Run from this folder:   py check_test_data.py      (needs pydantic: pip install -r ../../ai/requirements.txt)
Prints OK, or one FAIL line per problem.
"""

import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "ai"))

from pydantic import ValidationError  # noqa: E402

from parser_schema import SCHEMA_VERSION, Intent, ParsedMessage  # noqa: E402

problems = []


def check(ok, text):
    if not ok:
        problems.append(text)


def words(s):
    return re.findall(r"[a-z0-9]+", s.lower())


# ---------------------------------------------------------------- customers
with open(HERE / "test_customers.csv", encoding="utf-8", newline="") as f:
    reader = csv.DictReader(f)
    check(reader.fieldnames == ["name", "customer_type", "business_name", "phone", "area"],
          "test_customers.csv: columns must be name,customer_type,business_name,phone,area")
    customers = list(reader)
check(len(customers) == 30, f"test_customers.csv: need 30 customers, found {len(customers)}")
names = [c["name"] for c in customers]
check(len(names) == len(set(names)), "test_customers.csv: names must be unique")
phones = [c["phone"] for c in customers if c["phone"]]
check(len(phones) == len(set(phones)), "test_customers.csv: phones must be unique")
for n, c in enumerate(customers, start=2):
    check(c["customer_type"] in {"regular", "shop"}, f"customers row {n}: customer_type must be regular or shop")
    check(c["phone"] == "" or re.fullmatch(r"\+92\d{10}", c["phone"]), f"customers row {n}: phone must be +92 and 10 digits, or blank")
    check(c["customer_type"] != "shop" or c["business_name"], f"customers row {n}: a shop needs a business_name")


def customers_matching(typed):
    """Customers whose name, business name or area contain every word typed."""
    w = set(words(typed))
    return [c["name"] for c in customers if w <= set(words(f"{c['name']} {c['business_name']} {c['area']}"))]


# ---------------------------------------------------------------- catalogue
with open(ROOT / "docs" / "catalogue" / "electronics_catalogue.csv", encoding="utf-8", newline="") as f:
    products = {r["display_name"] for r in csv.DictReader(f)}

# ---------------------------------------------------------------- orders
data = json.loads((HERE / "test_orders.json").read_text(encoding="utf-8"))
check(data.get("schema_version") == SCHEMA_VERSION, "test_orders.json: schema_version does not match ai/parser_schema.py")
orders = data["orders"]
check(len(orders) == 100, f"need 100 orders, found {len(orders)}")
ids = [o["id"] for o in orders]
check(len(ids) == len(set(ids)), "order ids must be unique")

langs = Counter(o["language"] for o in orders)
check(langs == Counter({"roman_urdu": 50, "urdu": 25, "english": 25}), f"language mix should be 50/25/25, found {dict(langs)}")

voice = Counter()
noisy = Counter()
for o in orders:
    oid = o["id"]
    try:
        p = ParsedMessage.model_validate(o["expected"])
    except ValidationError as err:
        problems.append(f"{oid}: expected answer does not fit the schema:\n{err}")
        continue

    # items: same rules as ai/check_parser_examples.py
    if p.intent == Intent.ORDER:
        check(p.items, f"{oid}: an order needs items")
    elif p.intent == Intent.STOCK_QUERY:
        check(len(p.items) == 1 and p.customer_name is None, f"{oid}: a stock query has one item and no customer")
    else:
        check(not p.items, f"{oid}: {p.intent.value} must have no items")
    for item in p.items:
        check(item.text in o["message"], f"{oid}: item text '{item.text}' is not in the message word for word")
        check(item.item == item.item.lower() and item.item.isascii(), f"{oid}: item '{item.item}' must be lowercase English")
        for d in item.details:
            check(not re.search(r"watt|typc|type c|c type|meter|metre", d, re.I), f"{oid}: detail '{d}' is not normalised")

    # product matches
    matches = o.get("item_matches", [])
    check(len(matches) == len(p.items), f"{oid}: item_matches must have one entry per item")
    for m in matches:
        if m.get("match") is None:
            check(m.get("why") in {"several fit", "not in catalogue"}, f"{oid}: a null match needs why = 'several fit' or 'not in catalogue'")
        else:
            check(m["match"] in products, f"{oid}: '{m['match']}' is not a display_name in the catalogue")

    # customer match
    cm = o.get("customer_match")
    if p.customer_name is None:
        check(cm is None, f"{oid}: no customer name, so customer_match must be null")
    else:
        check(p.customer_name.isascii() and all(w[0].isupper() for w in p.customer_name.split()),
              f"{oid}: customer_name must be in English letters with capital first letters")
        found = customers_matching(p.customer_name)
        if cm == "ask":
            check(len(found) >= 2, f"{oid}: customer_match 'ask' but '{p.customer_name}' fits {found}")
        elif cm == "new":
            check(not found, f"{oid}: customer_match 'new' but '{p.customer_name}' fits {found}")
        else:
            check(cm in names, f"{oid}: customer_match '{cm}' is not in test_customers.csv")
            check(found == [cm], f"{oid}: '{p.customer_name}' should fit only {cm}, fits {found}")

    if "voice" in o:
        voice[o["voice"]["member"]] += 1
        noisy[o["voice"]["member"]] += o["voice"]["noise"]

check(sorted(voice) == [1, 2, 3, 4, 5] and all(v == 6 for v in voice.values()), f"each of 5 members needs 6 voice notes, found {dict(voice)}")
check(all(noisy[m] >= 2 for m in range(1, 6)), f"each member needs at least 2 noisy voice notes, found {dict(noisy)}")

if problems:
    for p in problems:
        print("FAIL", p)
    raise SystemExit(1)
items = sum(len(o["expected"]["items"]) for o in orders)
print(f"OK  {len(orders)} orders ({items} items), {len(customers)} customers, {sum(voice.values())} voice notes")
