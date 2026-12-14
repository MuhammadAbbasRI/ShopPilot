"""Load the two DEMO shops (all invented data). Run once, after "alembic upgrade head":

    python -m app.seed_demo

What it does:
1. ABC Traders (DEMO): demo products, customers and owner login from db/demo/demo_data.sql.
2. XYZ Electronics (DEMO): its own owner login, so we can prove two shops never see each other's data.
3. Loads the demo catalogue into BOTH shops through the real CSV upload (WBS task "Products").
   When Abbas's electronics catalogue CSV is ready, load it the same way:
       python -m app.seed_demo --catalogue path/to/catalogue.csv
Never run this on a real shop's database.
"""
import argparse
import sys

from sqlalchemy import text

from .config import settings
from .db import ROOT, engine, run_sql_file
from .security import hash_password
from .services.csv_import import import_products

DEMO = ROOT / "db" / "demo"
SHOPS = {"ABC Traders (DEMO)": "+923000000001", "XYZ Electronics (DEMO)": "+923000000002"}


def load_csv(conn, shop_name: str, path) -> dict:
    shop_id, user_id = conn.execute(text("""SELECT s.id, u.id FROM shops s JOIN users u ON u.shop_id = s.id
                                            WHERE s.name = :n AND u.role = 'owner' ORDER BY u.id LIMIT 1"""),
                                    {"n": shop_name}).one()
    result = import_products(conn, shop_id, user_id, open(path, "rb").read(), dry_run=False)
    print(f"  {shop_name}: {path.name if hasattr(path, 'name') else path}: "
          f"{result['rows_ok']} rows saved, {result['rows_with_errors']} with errors")
    for e in result["errors"]:
        print(f"    row {e['row']} ({e['column']}): {e['message']}")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="Load the ShopPilot demo shops (invented data).")
    ap.add_argument("--catalogue", help="an extra products CSV to load into BOTH demo shops (e.g. Abbas's catalogue)")
    args = ap.parse_args()

    with engine.begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM shops WHERE name = 'ABC Traders (DEMO)'")).first()
        if not exists:
            print("Loading demo shops, products and customers ...")
            run_sql_file(conn, DEMO / "demo_data.sql")
            # second demo shop gets its own owner, for the "one shop never sees another" checks
            conn.execute(text("""INSERT INTO users (shop_id, name, phone, password_hash, role)
                                 SELECT id, 'Demo Owner XYZ', '+923000000002', 'x', 'owner'
                                 FROM shops WHERE name = 'XYZ Electronics (DEMO)'"""))
            conn.execute(text("UPDATE shops SET phone = '+924200000002', city = 'Lahore' WHERE name = 'XYZ Electronics (DEMO)'"))
            # demo passwords are real bcrypt hashes of DEMO_PASSWORD (default "demo-password")
            for phone in SHOPS.values():
                conn.execute(text("UPDATE users SET password_hash = :h WHERE phone = :p"),
                             {"h": hash_password(settings.demo_password), "p": phone})
            print("Loading the demo catalogue through the CSV upload ...")
            load_csv(conn, "XYZ Electronics (DEMO)", DEMO / "demo_catalogue_base.csv")
            for shop in SHOPS:
                load_csv(conn, shop, DEMO / "demo_catalogue_extra.csv")
        else:
            print("The demo shops are already loaded; nothing to do for them.")
        if args.catalogue:
            print(f"Loading {args.catalogue} into both demo shops ...")
            for shop in SHOPS:
                load_csv(conn, shop, args.catalogue)

    print("\nDone. Demo logins (password = DEMO_PASSWORD in your .env, default demo-password):")
    for shop, phone in SHOPS.items():
        print(f"  {shop}: {phone}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
