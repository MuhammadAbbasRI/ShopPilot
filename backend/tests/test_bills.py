"""WBS Week 3 (Ali): Draft bill, and Stock and khata.

Draft bill      : "Turn a read order into a bill for the matched customer, with prices and totals.
                   Flag unknown items. Unconfirmed invoices expire after 24 hours."
Stock and khata : "The customer's Confirm makes exactly one numbered bill, even if tapped twice.
                   Stock goes down and the bill adds to the customer's balance."
"""
import json
import threading
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

API = "/api/v1"
SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "api" / "samples"
WA_ID = iter(range(1000, 100000))


def _sample(name):
    p = SAMPLES / f"{name}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _ids(client, h):
    prods = {p["model"]: p["id"] for p in client.get(f"{API}/products?page_size=100", headers=h).json()["items"]}
    custs = {c["phone"]: c["id"] for c in client.get(f"{API}/customers?page_size=100", headers=h).json()["items"]}
    return prods, custs


def _order(client, h, text_="1 Beta 140 black automatic", **extra):
    r = client.post(f"{API}/orders", headers=h, json={"source": "whatsapp_text", "order_text": text_, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _draft(client, h, items, customer_id=None, order_text="test order"):
    o = _order(client, h, order_text)
    r = client.post(f"{API}/orders/{o['id']}/draft-bill", headers=h,
                    json={"customer_id": customer_id, "items": items})
    assert r.status_code == 201, r.text
    return r.json()


def _stock(client, h, pid):
    return client.get(f"{API}/products/{pid}", headers=h).json()["stock_qty"]


def _balance(client, h, cid):
    return client.get(f"{API}/customers/{cid}/khata", headers=h).json()["balance"]


def _sana_bill(client, abc):
    prods, custs = _ids(client, abc)
    return _draft(client, abc, customer_id=custs["+923000000103"], items=[
        {"product_id": prods["WM-140A"], "text": "Beta 140 black automatic", "quantity": 1, "match_confidence": 0.91},
        {"product_id": None, "text": "pedestal pankha", "quantity": 1, "match_confidence": 0.32}])


def _ready_bill(client, abc, model="FN-100", qty=1, phone="+923000000101"):
    """A clean bill (no flagged lines) for a customer who agreed to WhatsApp, already sent."""
    prods, custs = _ids(client, abc)
    b = _draft(client, abc, customer_id=custs[phone],
               items=[{"product_id": prods[model], "text": model, "quantity": qty, "match_confidence": 0.95}])
    r = client.post(f"{API}/bills/{b['id']}/send", headers=abc)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ orders
def test_order_is_saved_and_a_repeated_whatsapp_message_is_refused(client, abc):
    wa = f"wamid.TEST{next(WA_ID)}"
    o = _order(client, abc, "Sana baji ke liye 1 Beta 140", wa_message_id=wa, customer_name_typed="Sana")
    assert o["status"] == "open" and o["parse_status"] == "pending" and o["customer_name_typed"] == "Sana"
    sample = _sample("order_create.response")
    assert set(o) == set(sample)
    again = client.post(f"{API}/orders", headers=abc, json={"source": "whatsapp_text", "order_text": "x",
                                                             "wa_message_id": wa})
    assert again.status_code == 409 and again.json()["error"]["code"] == "duplicate_message"


def test_order_keeps_the_parsers_answer(client, abc):
    parsed = {"intent": "order", "customer_name": "Sana", "payment": "credit",
              "items": [{"text": "2 darjan fan", "item": "fan", "quantity": 2, "unit": "dozen"}], "note": None}
    o = _order(client, abc, "Sana 2 darjan fan udhaar", parsed=parsed)
    assert o["parse_status"] == "parsed"
    bad = client.post(f"{API}/orders", headers=abc, json={"source": "whatsapp_text", "order_text": "x",
                                                           "parsed": {"hello": 1}})
    assert bad.status_code == 422


# ------------------------------------------------------------------ draft bill
def test_draft_bill_has_prices_totals_and_flags_the_unknown_item(client, abc):
    b = _sana_bill(client, abc)
    assert b["status"] == "draft" and b["bill_no"] is None
    # Same numbers as the API list sample (draft_bill.response): 100,000 - 4% = 96,000; tax inside 15,254.24
    assert (b["subtotal"], b["discount_total"], b["total"], b["tax_included"]) == (100000.0, 4000.0, 96000.0, 15254.24)
    ok, unknown = b["lines"]
    assert ok["brand"] == "Beta" and ok["model"] == "WM-140A" and ok["discount_pct"] == 4.0
    assert ok["warranty_text"] == "1 year; motor 5 years; PCB kit 2 years" and ok["needs_review"] is False
    assert unknown["product_id"] is None and unknown["needs_review"] is True and unknown["unit_price"] == 0.0
    assert unknown["description"] == "pedestal pankha"


def test_draft_bill_answer_has_exactly_the_fields_of_the_api_list(client, abc):
    b = _sana_bill(client, abc)
    sample = _sample("draft_bill.response")
    assert set(b) == set(sample)
    assert set(b["lines"][0]) == set(sample["lines"][0])
    assert set(b["shop"]) == set(sample["shop"]) and set(b["customer"]) == set(sample["customer"])
    assert set(client.get(f"{API}/bills/{b['id']}", headers=abc).json()) == set(_sample("bill_get.response"))


def test_abbas_matched_item_shape_and_dozen_becomes_pieces(client, abc):
    prods, custs = _ids(client, abc)
    b = _draft(client, abc, customer_id=custs["+923000000101"], items=[
        {"item": {"text": "2 darjan Alpha pankhe", "item": "fan", "brand": "Alpha", "model": None,
                  "details": [], "quantity": 2, "unit": "dozen"},
         "product_id": prods["FN-100"], "match_confidence": 0.95, "needs_review": False}])
    line = b["lines"][0]
    assert line["quantity"] == 24 and line["unit"] == "piece" and line["needs_review"] is False


def test_matcher_unsure_or_low_confidence_is_flagged(client, abc):
    prods, _ = _ids(client, abc)
    b = _draft(client, abc, items=[
        {"product_id": prods["FN-100"], "text": "pankha", "quantity": 1, "match_confidence": 0.95, "needs_review": True},
        {"product_id": prods["TV-43Q"], "text": "43 LED", "quantity": 1, "match_confidence": 0.5},
        {"product_id": prods["AC-18INV"], "text": "dedh ton", "quantity": 1, "match_confidence": 0.9}])
    assert [l["needs_review"] for l in b["lines"]] == [True, True, False]


def test_unit_that_cannot_be_converted_is_flagged(client, abc):
    prods, _ = _ids(client, abc)
    b = _draft(client, abc, items=[{"product_id": prods["FN-100"], "text": "1 dabba fan", "quantity": 1,
                                    "unit": "box", "match_confidence": 0.95}])
    assert b["lines"][0]["needs_review"] is True and b["lines"][0]["quantity"] == 1


def test_shop_customer_gets_the_wholesale_price_and_the_dealer_discount(client, abc):
    """Decided 14 Dec 2026: a dealer pays the wholesale price AND gets his dealer discount on it."""
    prods, custs = _ids(client, abc)
    usman = custs["+923000000102"]                    # a shop customer: shop default 6%
    b = _draft(client, abc, customer_id=usman,
               items=[{"product_id": prods["FN-100"], "text": "fan", "quantity": 2, "match_confidence": 1}])
    assert b["lines"][0]["discount_pct"] == 6.0
    r = client.post(f"{API}/products", headers=abc, json={
        "category_id": 1, "brand_id": 1, "model": "WS-TEST-1", "display_name": "Alpha wholesale test (DEMO)",
        "retail_price": 10000, "wholesale_price": 9000})
    assert r.status_code == 201, r.text
    b = _draft(client, abc, customer_id=usman,
               items=[{"product_id": r.json()["id"], "text": "x", "quantity": 1, "match_confidence": 1}])
    line = b["lines"][0]
    assert (line["unit_price"], line["retail_price"], line["discount_pct"]) == (9000.0, 10000.0, 6.0)
    assert (line["discount_amount"], line["line_total"]) == (540.0, 8460.0)          # 9,000 - 6% = 8,460
    regular = _draft(client, abc, customer_id=custs["+923000000101"],
                     items=[{"product_id": r.json()["id"], "text": "x", "quantity": 1, "match_confidence": 1}])
    assert (regular["lines"][0]["unit_price"], regular["lines"][0]["discount_pct"]) == (10000.0, 4.0)
    own = client.patch(f"{API}/bills/{b['id']}", headers=abc,
                       json={"lines": [{"product_id": r.json()["id"], "quantity": 1, "discount_pct": 10}]}).json()
    assert (own["lines"][0]["unit_price"], own["lines"][0]["line_total"]) == (9000.0, 8100.0)  # shopkeeper's choice wins


def test_one_order_one_live_bill(client, abc):
    prods, _ = _ids(client, abc)
    o = _order(client, abc)
    items = [{"product_id": prods["FN-100"], "text": "fan", "quantity": 1, "match_confidence": 1}]
    assert client.post(f"{API}/orders/{o['id']}/draft-bill", headers=abc, json={"items": items}).status_code == 201
    r = client.post(f"{API}/orders/{o['id']}/draft-bill", headers=abc, json={"items": items})
    assert r.status_code == 409 and r.json()["error"]["code"] == "order_already_billed"


def test_draft_bill_checks_its_input(client, abc):
    o = _order(client, abc)
    no_items = client.post(f"{API}/orders/{o['id']}/draft-bill", headers=abc, json={"items": []})
    assert no_items.status_code == 422
    nothing = client.post(f"{API}/orders/{o['id']}/draft-bill", headers=abc, json={"items": [{"quantity": 1}]})
    assert nothing.status_code == 422
    wrong_customer = client.post(f"{API}/orders/{o['id']}/draft-bill", headers=abc,
                                 json={"customer_id": 999999, "items": [{"text": "x"}]})
    assert wrong_customer.status_code == 422
    assert wrong_customer.json()["error"]["details"]["fields"][0]["field"] == "customer_id"


def test_one_shop_cannot_use_another_shops_order_product_or_bill(client, abc, xyz):
    prods_abc, _ = _ids(client, abc)
    o_xyz = _order(client, xyz)
    r = client.post(f"{API}/orders/{o_xyz['id']}/draft-bill", headers=abc, json={"items": [{"text": "x"}]})
    assert r.status_code == 404
    r = client.post(f"{API}/orders/{o_xyz['id']}/draft-bill", headers=xyz,
                    json={"items": [{"product_id": prods_abc["FN-100"], "text": "x"}]})
    assert r.status_code == 422
    b = _sana_bill(client, abc)
    for call in (client.get(f"{API}/bills/{b['id']}", headers=xyz),
                 client.post(f"{API}/bills/{b['id']}/send", headers=xyz),
                 client.post(f"{API}/bills/{b['id']}/confirm", headers=xyz),
                 client.patch(f"{API}/bills/{b['id']}", headers=xyz, json={"show_tax": False})):
        assert call.status_code == 404
    assert b["id"] not in [x["id"] for x in client.get(f"{API}/bills?page_size=100", headers=xyz).json()["items"]]


# ------------------------------------------------------------------ change (PATCH)
def test_shopkeeper_picks_the_product_then_totals_match_the_sample(client, abc):
    prods, _ = _ids(client, abc)
    b = _sana_bill(client, abc)
    r = client.patch(f"{API}/bills/{b['id']}", headers=abc, json={"lines": [
        {"product_id": prods["WM-140A"], "quantity": 1, "discount_pct": 4},
        {"product_id": prods["FN-100"], "quantity": 1, "discount_pct": 4}], "customer_change_request": False})
    assert r.status_code == 200, r.text
    p = r.json()
    # bill_patch.response: 115,000 - 4,600 = 110,400; tax inside 18,254.24
    assert (p["subtotal"], p["discount_total"], p["total"], p["tax_included"]) == (115000.0, 4600.0, 110400.0, 18254.24)
    assert [l["needs_review"] for l in p["lines"]] == [False, False]
    assert p["lines"][1]["match_confidence"] == 1.0 and p["lines"][1]["brand"] == "Alpha"


def test_two_changes_at_most_and_tax_line_choice(client, abc):
    b = _sana_bill(client, abc)
    for n in (1, 2):
        r = client.patch(f"{API}/bills/{b['id']}", headers=abc, json={"customer_change_request": True})
        assert r.json()["change_count"] == n
    third = client.patch(f"{API}/bills/{b['id']}", headers=abc, json={"customer_change_request": True})
    assert third.status_code == 409 and third.json()["error"]["code"] == "change_limit_reached"
    r = client.patch(f"{API}/bills/{b['id']}", headers=abc, json={"show_tax": False})
    assert r.json()["show_tax"] is False


# ------------------------------------------------------------------ send
def test_send_is_refused_with_the_api_list_codes(client, abc):
    prods, custs = _ids(client, abc)
    flagged = _sana_bill(client, abc)
    r = client.post(f"{API}/bills/{flagged['id']}/send", headers=abc)
    assert r.status_code == 409 and r.json()["error"]["code"] == "lines_need_review"

    item = [{"product_id": prods["FN-100"], "text": "fan", "quantity": 1, "match_confidence": 1}]
    walk_in = _draft(client, abc, items=item)
    assert client.post(f"{API}/bills/{walk_in['id']}/send", headers=abc).json()["error"]["code"] == "customer_missing"

    no_phone = client.post(f"{API}/customers", headers=abc, json={"name": "Counter Customer (DEMO)"}).json()
    b = _draft(client, abc, customer_id=no_phone["id"], items=item)
    assert client.post(f"{API}/bills/{b['id']}/send", headers=abc).json()["error"]["code"] == "customer_no_phone"

    new = client.post(f"{API}/customers", headers=abc, json={"name": "No Consent (DEMO)", "phone": "+923000000777"}).json()
    b = _draft(client, abc, customer_id=new["id"], items=item)
    assert client.post(f"{API}/bills/{b['id']}/send", headers=abc).json()["error"]["code"] == "consent_missing"


def test_send_starts_the_24_hour_clock_and_copies_payment_details(client, abc):
    b = _ready_bill(client, abc)
    assert b["status"] == "sent" and b["sent_at"] and b["expires_at"]
    assert b["payment_details"] and b["payment_details"][0]["account_number"] == "DEMO-0000-0001"
    assert set(b) == set(_sample("bill_send.response"))
    from app.db import engine
    with engine.connect() as conn:
        hours = conn.execute(text("SELECT extract(epoch FROM expires_at - sent_at) / 3600 FROM bills WHERE id = :id"),
                             {"id": b["id"]}).scalar_one()
    assert round(float(hours)) == 24


# ------------------------------------------------------------------ confirm: stock and khata
def test_confirm_numbers_the_bill_takes_stock_out_and_adds_to_khata(client, abc):
    prods, custs = _ids(client, abc)
    bilal = custs["+923000000101"]
    stock0, bal0 = _stock(client, abc, prods["FN-100"]), _balance(client, abc, bilal)
    b = _ready_bill(client, abc, qty=2)
    r = client.post(f"{API}/bills/{b['id']}/confirm", headers=abc)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == set(_sample("bill_confirm.response"))
    assert body["status"] == "confirmed" and body["already_confirmed"] is False and body["bill_no"] >= 1
    assert _stock(client, abc, prods["FN-100"]) == stock0 - 2
    assert _balance(client, abc, bilal) == bal0 + b["total"]
    got = client.get(f"{API}/bills/{b['id']}", headers=abc).json()
    assert got["bill_no"] == body["bill_no"] and got["payment_status"] == "unpaid" and got["due"] == b["total"]


def test_confirm_twice_gives_the_same_number_and_changes_nothing(client, abc):
    prods, custs = _ids(client, abc)
    b = _ready_bill(client, abc)
    first = client.post(f"{API}/bills/{b['id']}/confirm", headers=abc).json()
    stock1, bal1 = _stock(client, abc, prods["FN-100"]), _balance(client, abc, custs["+923000000101"])
    second = client.post(f"{API}/bills/{b['id']}/confirm", headers=abc).json()
    assert second == {**first, "already_confirmed": True}
    assert _stock(client, abc, prods["FN-100"]) == stock1
    assert _balance(client, abc, custs["+923000000101"]) == bal1


def test_two_taps_at_the_same_moment_make_one_bill(client, abc):
    """Two Confirm requests at the same moment. To make "the same moment" certain, the test itself holds
    the bill locked while both taps arrive, then lets go: both taps are waiting together, and the row
    lock must still give ONE bill number, ONE stock movement and ONE khata entry."""
    import time

    from app.db import engine
    from app.main import app
    prods, custs = _ids(client, abc)
    b = _ready_bill(client, abc)
    stock0, bal0 = _stock(client, abc, prods["FN-100"]), _balance(client, abc, custs["+923000000101"])
    answers = []

    def tap():
        with TestClient(app) as c:
            answers.append(c.post(f"{API}/bills/{b['id']}/confirm", headers=abc).json())

    with engine.connect() as hold:
        hold.begin()
        hold.execute(text("SELECT 1 FROM bills WHERE id = :id FOR UPDATE"), {"id": b["id"]})
        threads = [threading.Thread(target=tap) for _ in range(2)]
        [t.start() for t in threads]
        time.sleep(1.0)                                  # both taps are now waiting for the lock
        assert answers == []
        hold.rollback()                                  # let go
    [t.join() for t in threads]
    assert len(answers) == 2 and len({a["bill_no"] for a in answers}) == 1
    assert sorted(a["already_confirmed"] for a in answers) == [False, True]
    assert _stock(client, abc, prods["FN-100"]) == stock0 - 1
    assert _balance(client, abc, custs["+923000000101"]) == bal0 + b["total"]


def test_bill_numbers_follow_each_other(client, abc):
    n1 = client.post(f"{API}/bills/{_ready_bill(client, abc)['id']}/confirm", headers=abc).json()["bill_no"]
    n2 = client.post(f"{API}/bills/{_ready_bill(client, abc)['id']}/confirm", headers=abc).json()["bill_no"]
    assert n2 == n1 + 1


def test_confirm_is_refused_for_flagged_lines(client, abc):
    b = _sana_bill(client, abc)
    r = client.post(f"{API}/bills/{b['id']}/confirm", headers=abc)
    assert r.status_code == 409 and r.json()["error"]["code"] == "lines_need_review"
    assert client.get(f"{API}/bills/{b['id']}", headers=abc).json()["status"] == "draft"


def test_confirmed_bill_cannot_be_changed_or_sent(client, abc):
    b = _ready_bill(client, abc)
    client.post(f"{API}/bills/{b['id']}/confirm", headers=abc)
    r = client.patch(f"{API}/bills/{b['id']}", headers=abc, json={"customer_change_request": True})
    assert r.status_code == 409 and r.json()["error"]["code"] == "bill_not_editable"
    r = client.post(f"{API}/bills/{b['id']}/send", headers=abc)
    assert r.status_code == 409 and r.json()["error"]["code"] == "bill_not_sendable"


def test_walk_in_and_service_lines(client, xyz):
    """Counter sale with no customer: stock goes down, no khata. A service (AC fitting) has no stock."""
    prods, _ = _ids(client, xyz)
    stock0 = _stock(client, xyz, prods["AC-18INV"])
    b = _draft(client, xyz, items=[
        {"product_id": prods["AC-18INV"], "text": "AC", "quantity": 1, "match_confidence": 1},
        {"product_id": prods["SERVICE-AC-INSTALL"], "text": "fitting", "quantity": 1, "match_confidence": 1}])
    assert b["customer"] is None and b["lines"][1]["unit"] == "job"
    r = client.post(f"{API}/bills/{b['id']}/confirm", headers=xyz)
    assert r.status_code == 200, r.text
    assert _stock(client, xyz, prods["AC-18INV"]) == stock0 - 1
    from app.db import engine
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM khata_entries WHERE bill_id = :id"), {"id": b["id"]}).scalar() == 0


def test_free_plan_monthly_limit(client, abc):
    from app.db import engine
    b = _ready_bill(client, abc)
    with engine.begin() as conn:
        used = conn.execute(text("""SELECT count(*) FROM bills b JOIN shops s ON s.id = b.shop_id
                                    WHERE s.name = 'ABC Traders (DEMO)' AND b.bill_no IS NOT NULL""")).scalar()
        conn.execute(text("UPDATE shops SET monthly_bill_limit = :n WHERE name = 'ABC Traders (DEMO)'"),
                     {"n": max(used, 1)})
    try:
        r = client.post(f"{API}/bills/{b['id']}/confirm", headers=abc)
        assert r.status_code == 409 and r.json()["error"]["code"] == "bill_limit_reached"
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE shops SET monthly_bill_limit = 100 WHERE name = 'ABC Traders (DEMO)'"))


# ------------------------------------------------------------------ expiry
def test_unconfirmed_invoice_expires_after_its_time(client, abc):
    from app import jobs
    from app.db import engine
    b = _ready_bill(client, abc)
    with engine.begin() as conn:
        conn.execute(text("UPDATE bills SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": b["id"]})
    r = client.post(f"{API}/bills/{b['id']}/confirm", headers=abc)
    assert r.status_code == 409 and r.json()["error"]["code"] in ("bill_expired", "bill_not_confirmable")
    assert client.get(f"{API}/bills/{b['id']}", headers=abc).json()["status"] == "expired"
    b2 = _ready_bill(client, abc)
    with engine.begin() as conn:
        conn.execute(text("UPDATE bills SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": b2["id"]})
    assert jobs.expire_bills() >= 1                      # the job for all shops
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM bills WHERE id = :id"), {"id": b2["id"]}).scalar() == "expired"


def test_send_again_restarts_the_clock(client, abc):
    b = _ready_bill(client, abc)
    again = client.post(f"{API}/bills/{b['id']}/send", headers=abc).json()
    assert again["status"] == "sent" and again["expires_at"] >= b["expires_at"]


# ------------------------------------------------------------------ khata
def test_khata_has_running_balance_and_the_api_list_fields(client, abc):
    _, custs = _ids(client, abc)
    usman = custs["+923000000102"]
    for _ in range(2):
        b = _ready_bill(client, abc, phone="+923000000102")
        client.post(f"{API}/bills/{b['id']}/confirm", headers=abc)
    k = client.get(f"{API}/customers/{usman}/khata", headers=abc).json()
    sample = _sample("customer_khata.response")
    assert set(k) == set(sample) and set(k["entries"][0]) == set(sample["entries"][0])
    running = 0.0
    for e in k["entries"]:
        running = round(running + e["debit"] - e["credit"], 2)
        assert e["running_balance"] == running
        assert e["entry_type"] in ("sale", "payment", "sale_cancel", "payment_reversal", "opening_balance", "adjustment")
        if e["entry_type"] == "sale":
            assert e["bill_no"] is not None and e["debit"] > 0
    assert k["balance"] == running
    later = client.get(f"{API}/customers/{usman}/khata?from=2099-01-01", headers=abc).json()
    assert later["entries"] == [] and later["balance"] == k["balance"]


def test_khata_of_another_shops_customer_is_not_found(client, abc, xyz):
    _, custs = _ids(client, abc)
    assert client.get(f"{API}/customers/{custs['+923000000101']}/khata", headers=xyz).status_code == 404


# ------------------------------------------------------------------ list and PDF
def test_bill_list_filters_and_fields(client, abc):
    _sana_bill(client, abc)
    r = client.get(f"{API}/bills?status=draft&page_size=5", headers=abc).json()
    assert r["items"] and all(i["status"] == "draft" for i in r["items"]) and r["page_size"] == 5
    sample = _sample("bills_list.response")
    assert set(r) == set(sample) and set(r["items"][0]) == set(sample["items"][0])
    assert any(i["needs_review"] for i in r["items"])
    sana = client.get(f"{API}/bills?search=sana", headers=abc).json()["items"]
    assert sana and all(i["customer"]["name"].startswith("Sana") for i in sana)
    assert client.get(f"{API}/bills?status=lost", headers=abc).status_code == 422
    assert client.get(f"{API}/bills?from=2099-01-01", headers=abc).json()["total"] == 0


def test_pdf_uses_hannans_part_or_says_it_is_not_ready(client, abc):
    b = _ready_bill(client, abc)
    r = client.get(f"{API}/bills/{b['id']}/pdf", headers=abc)
    try:
        import pdf.invoice  # noqa: F401  (Hannan's part, when it is in the repo)
        has_pdf = True
    except Exception:
        has_pdf = False
    if has_pdf:
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
    else:
        assert r.status_code == 503 and r.json()["error"]["code"] == "pdf_not_ready"
