"""
ai/load_demo_data.py - load the 200-item electronics catalogue, the 30 motorcycle spare parts and
the 30 test customers into a DEMO shop, through the backend's real CSV import (same rules as the
dashboard upload). The bike parts need migration 0004 (the "Motorcycle Part" category).

Run from the repo root, with DATABASE_URL set, after migrations and seed_demo:
    python -m ai.load_demo_data                      (shop "ABC Traders (DEMO)")
    python -m ai.load_demo_data "XYZ Electronics (DEMO)"

Safe to run twice: products already in the shop are skipped by the import, and customers whose
name is already saved are left out. The test customers are loaded WITHOUT phone numbers (all
invented), so nothing is ever sent to them.
"""
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(shop_name: str) -> None:
    from sqlalchemy import text

    from backend.app.db import engine
    from backend.app.services.csv_import import import_customers, import_products

    with engine.begin() as conn:
        row = conn.execute(text("""SELECT s.id AS shop_id, u.id AS user_id FROM shops s JOIN users u ON u.shop_id = s.id
                                   WHERE s.name = :n ORDER BY u.id LIMIT 1"""), {"n": shop_name}).mappings().first()
        if row is None:
            raise SystemExit(f"No shop called {shop_name!r}")
        if "(DEMO)" not in shop_name:
            raise SystemExit("Only for DEMO shops")
        shop_id, user_id = row["shop_id"], row["user_id"]

        have = {m.lower() for m in conn.execute(text("SELECT model FROM products WHERE shop_id = :s"),
                                                {"s": shop_id}).scalars()}
        for name in ("electronics_catalogue.csv", "bike_parts_catalogue.csv"):
            with open(ROOT / "docs/catalogue" / name, encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                rows = [r for r in reader if r["model"].lower() not in have]
                fields = reader.fieldnames
            if not rows:
                print(f"{name}: all already loaded")
                continue
            out = io.StringIO()
            w = csv.DictWriter(out, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
            res = import_products(conn, shop_id, user_id, out.getvalue().encode("utf-8"), dry_run=False)
            print(f"{name}:", {k: v for k, v in res.items() if k != "errors"}, "errors:", res.get("errors", [])[:5])

        # Compare without "(DEMO)": the seed's "Sana Iqbal (DEMO)" and the test "Sana Iqbal" are one person.
        names = {n.lower().replace("(demo)", "").strip() for n in conn.execute(
            text("SELECT name FROM customers WHERE shop_id = :s"), {"s": shop_id}).scalars()}
        with open(ROOT / "docs/test_data/test_customers.csv", encoding="utf-8", newline="") as f:
            people = [r for r in csv.DictReader(f) if r["name"].lower() not in names]
        if people:
            out = io.StringIO()
            w = csv.DictWriter(out, fieldnames=["name", "customer_type", "business_name", "area"])
            w.writeheader()
            w.writerows({k: r[k] for k in ("name", "customer_type", "business_name", "area")} for r in people)
            res = import_customers(conn, shop_id, user_id, out.getvalue().encode("utf-8"), "customers.csv",
                                   dry_run=False, vcf_consent=False)
            print("Customers:", {k: v for k, v in res.items() if k != "errors"}, "errors:", res.get("errors", [])[:5])
        else:
            print("Customers: all already loaded")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "ABC Traders (DEMO)")
