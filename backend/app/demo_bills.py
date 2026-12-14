"""Put three example bills into ABC Traders (DEMO), made through the REAL Week 3 code, so the
dashboard (Shahwaiz), the PDF (Hannan) and the bot (Sarab) have bills to show. All data is invented.

Run from inside backend/, after  python -m app.seed_demo :
    python -m app.demo_bills

  Bilal  - Alpha AC-18INV         -> sent -> CONFIRMED (bill no. 1, stock down by 1, khata Dr)
           Week 4: pays Rs 100,000 cash (khata Cr) and the AC is DELIVERED; the rest stays unpaid
  Usman  - Gamma TV-43Q           -> SENT, waiting for the customer's Confirm (expires in 24 hours)
  Sana   - Beta WM-140A + "pedestal pankha" (unknown item) -> DRAFT with a flagged line

Runs only once: if the demo shop already has bills, it does nothing. The automatic tests never run it.
"""
from sqlalchemy import text

from .db import engine
from .deps import CurrentUser
from .routers.bills import confirm_bill, send_bill
from .routers.payments import BillPaymentIn, bill_payment, deliver_bill
from .routers.orders import DraftBillIn, OrderIn, create_order, draft_bill

SHOP = "ABC Traders (DEMO)"


def _ids(conn):
    u = conn.execute(text("""SELECT s.id AS shop_id, u.id AS user_id, u.role, u.name, u.phone
                             FROM shops s JOIN users u ON u.shop_id = s.id
                             WHERE s.name = :n ORDER BY u.id LIMIT 1"""), {"n": SHOP}).mappings().one()
    shop_id = u["shop_id"]
    customers = dict(conn.execute(text("SELECT phone, id FROM customers WHERE shop_id = :s"), {"s": shop_id}).all())
    products = dict(conn.execute(text("SELECT model, id FROM products WHERE shop_id = :s"), {"s": shop_id}).all())
    return CurrentUser(user_id=u["user_id"], shop_id=shop_id, role=u["role"], name=u["name"], phone=u["phone"]), customers, products


def _bill(conn, user, *, order_text, typed, customer_id, items, source="whatsapp_text"):
    order = create_order(OrderIn(source=source, order_text=order_text, customer_name_typed=typed), user, conn)
    return draft_bill(order["id"], DraftBillIn(customer_id=customer_id, items=items), user, conn)


def main() -> None:
    with engine.begin() as conn:
        user, customers, products = _ids(conn)
        if conn.execute(text("SELECT count(*) FROM bills WHERE shop_id = :s"), {"s": user.shop_id}).scalar_one():
            print(f"{SHOP} already has bills: nothing done.")
            return

        b1 = _bill(conn, user, order_text="Bilal bhai ko 1 dedh ton inverter AC bhej do", typed="Bilal",
                   customer_id=customers["+923000000101"],
                   items=[{"product_id": products["AC-18INV"], "text": "dedh ton inverter AC", "quantity": 1,
                           "match_confidence": 0.93}])
        send_bill(b1["id"], user, conn)
        c1 = confirm_bill(b1["id"], user, conn)
        bill_payment(b1["id"], BillPaymentIn(amount=100000, method="cash"), user, conn)     # Week 4
        deliver_bill(b1["id"], user, conn)

        b2 = _bill(conn, user, order_text="Usman Raza ke liye 1 Gamma 43 inch LED", typed="Usman",
                   customer_id=customers["+923000000102"],
                   items=[{"product_id": products["TV-43Q"], "text": "Gamma 43 inch LED", "quantity": 1,
                           "match_confidence": 0.88}])
        send_bill(b2["id"], user, conn)

        b3 = _bill(conn, user, source="whatsapp_voice",
                   order_text="Sana baji ke liye 1 Beta 140 black automatic aur ek pedestal pankha", typed="Sana",
                   customer_id=customers["+923000000103"],
                   items=[{"product_id": products["WM-140A"], "text": "Beta 140 black automatic", "quantity": 1,
                           "match_confidence": 0.91},
                          {"product_id": None, "text": "pedestal pankha", "quantity": 1, "match_confidence": 0.32}])

    print(f"{SHOP}: 3 demo bills made with the real billing code.")
    print(f"  Bilal: bill no. {c1['bill_no']} confirmed, Rs 100,000 paid in cash, delivered")
    print(f"  Usman: bill id {b2['id']} sent, waiting for Confirm")
    print(f"  Sana:  bill id {b3['id']} draft, 1 line flagged for the shopkeeper")


if __name__ == "__main__":
    main()
