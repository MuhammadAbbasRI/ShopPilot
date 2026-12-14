"""
ai/eval_matcher.py - checks the Product matcher and Customer finder against the 100 test orders
(docs/test_data/test_orders.json), using the parser's EXPECTED answers, so only matching is tested.

Run from the repo root:   py ai/eval_matcher.py        (add -v to list every miss)

An expected product name means: the matcher must pick that product without flagging it.
An expected null means: the matcher must NOT be sure (no product, or flagged for review).
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ai.matcher import Customer, Product, find_customer, match_item  # noqa: E402
from ai.parser_schema import OrderItem  # noqa: E402


def catalogue() -> list[Product]:
    out = []
    with open(ROOT / "docs/catalogue/electronics_catalogue.csv", encoding="utf-8") as f:
        for n, r in enumerate(csv.DictReader(f), start=1):
            out.append(Product(id=n, display_name=r["display_name"], model=r["model"], variant=r["variant"],
                               brand=r["brand"] or None, category=r["category"], unit=r["unit"],
                               retail_price=float(r["retail_price"]),
                               aliases=[a.strip() for a in (r["aliases"] or "").split("|") if a.strip()]))
    return out


def customers() -> list[Customer]:
    with open(ROOT / "docs/test_data/test_customers.csv", encoding="utf-8") as f:
        return [Customer(id=n, name=r["name"], area=r["area"] or None, business_name=r["business_name"] or None,
                         customer_type=r["customer_type"]) for n, r in enumerate(csv.DictReader(f), start=1)]


def main(verbose: bool) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    products, people = catalogue(), customers()
    by_id = {p.id: p for p in products}
    orders = json.loads((ROOT / "docs/test_data/test_orders.json").read_text(encoding="utf-8"))["orders"]
    item_ok = item_total = cust_ok = cust_total = 0
    for o in orders:
        exp = o["expected"]
        for it, want in zip(exp.get("items", []), o.get("item_matches", [])):
            item_total += 1
            m = match_item(OrderItem(**it), products)
            got = by_id[m.product_id].display_name if m.product_id else None
            good = (got == want["match"] and not m.needs_review) if want["match"] else (got is None or m.needs_review)
            item_ok += good
            if verbose and not good:
                print(f"ITEM {o['id']}: '{it['text']}' want {want['match']!r} got {got!r} "
                      f"conf {m.match_confidence} review {m.needs_review}")
        if "customer_match" in o and exp.get("customer_name"):
            cust_total += 1
            r = find_customer(exp["customer_name"], people)
            got = r.customer.name if r.customer else None
            want = o["customer_match"]
            if want == "ask":                       # several fit: the bot must ask, not pick
                good = r.customer is None and len(r.choices) > 1
            elif want in (None, "new"):              # nobody fits: a new customer
                good = r.customer is None and not r.choices
            else:
                good = got == want
            cust_ok += good
            if verbose and not good:
                print(f"CUST {o['id']}: '{exp['customer_name']}' want {want!r} got {got!r} "
                      f"choices {[c.name for c in r.choices]}")
    print(f"Products:  {item_ok}/{item_total} right ({item_ok / max(item_total, 1):.0%})")
    print(f"Customers: {cust_ok}/{cust_total} right ({cust_ok / max(cust_total, 1):.0%})")
    return 0


if __name__ == "__main__":
    sys.exit(main("-v" in sys.argv))
