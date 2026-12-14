"""WBS Week 4 (Ali): Payments and jobs.
"Mark bills paid and delivered, lower the balance, build reminder links, send the weekly summary and
enforce the 100-bill Free limit."  (The weekly summary and the timer are in test_jobs.py.)
"""
from urllib.parse import unquote

from sqlalchemy import text

from test_bills import API, _balance, _draft, _ids, _ready_bill, _sample, _stock

MEDIA = iter(range(1, 100000))


def _confirmed(client, h, **kw):
    b = _ready_bill(client, h, **kw)
    assert client.post(f"{API}/bills/{b['id']}/confirm", headers=h).status_code == 200
    return client.get(f"{API}/bills/{b['id']}", headers=h).json()


def _pay(client, h, bill_id, **body):
    return client.post(f"{API}/bills/{bill_id}/payments", headers=h, json=body)


def _shot(client, h, bill_id, media=None, method="bank_transfer"):
    return _pay(client, h, bill_id, method=method, proof_media_id=media or f"TEST-MEDIA-{next(MEDIA)}")


# ------------------------------------------------------------------ cash
def test_cash_part_then_rest_lowers_the_balance(client, abc):
    _, custs = _ids(client, abc)
    bilal = custs["+923000000101"]
    b = _confirmed(client, abc, qty=2)
    bal0 = _balance(client, abc, bilal)
    r = _pay(client, abc, b["id"], amount=10000, method="cash")
    assert r.status_code == 201
    body = r.json()
    assert set(body) == set(_sample("bill_payment_cash.response"))
    assert set(body["payment"]) == set(_sample("bill_payment_cash.response")["payment"])
    assert body["payment"]["status"] == "confirmed" and body["bill"]["payment_status"] == "partial"
    assert body["bill"]["due"] == b["total"] - 10000 and body["customer_balance"] == bal0 - 10000
    rest = _pay(client, abc, b["id"], amount=b["total"] - 10000, method="bank_transfer", reference="DEMO-REF").json()
    assert rest["bill"]["payment_status"] == "paid" and rest["bill"]["due"] == 0.0
    assert _balance(client, abc, bilal) == bal0 - b["total"]
    khata = client.get(f"{API}/customers/{bilal}/khata", headers=abc).json()["entries"]
    assert [e["entry_type"] for e in khata[-2:]] == ["payment", "payment"] and khata[-1]["credit"] == b["total"] - 10000


def test_cash_checks(client, abc, xyz):
    b = _confirmed(client, abc)
    too_much = _pay(client, abc, b["id"], amount=b["total"] + 1, method="cash")
    assert too_much.status_code == 422 and too_much.json()["error"]["details"]["fields"][0]["code"] == "more_than_due"
    assert _pay(client, abc, b["id"], method="cash").status_code == 422                     # no amount
    assert _pay(client, abc, b["id"], amount=100, method="gold").status_code == 422         # unknown method
    assert _pay(client, abc, b["id"], amount=100, method="cash").status_code == 201
    assert _pay(client, xyz, b["id"], amount=100, method="cash").status_code == 404         # other shop
    sent = _ready_bill(client, abc)
    r = _pay(client, abc, sent["id"], amount=100, method="cash")
    assert r.status_code == 409 and r.json()["error"]["code"] == "bill_not_confirmed"


def test_walk_in_cash_has_no_khata(client, xyz):
    prods, _ = _ids(client, xyz)
    b = _draft(client, xyz, items=[{"product_id": prods["AC-18INV"], "text": "AC", "quantity": 1, "match_confidence": 1}])
    client.post(f"{API}/bills/{b['id']}/confirm", headers=xyz)
    r = _pay(client, xyz, b["id"], amount=b["total"], method="cash").json()
    assert r["customer_balance"] is None and r["bill"]["payment_status"] == "paid"


# ------------------------------------------------------------------ screenshot + Paid / Not paid
def test_screenshot_before_confirm_counts_as_confirm(client, abc):
    prods, custs = _ids(client, abc)
    usman = custs["+923000000102"]
    b = _ready_bill(client, abc, phone="+923000000102")
    stock0, bal0 = _stock(client, abc, prods["FN-100"]), _balance(client, abc, usman)
    r = _shot(client, abc, b["id"], media="TEST-MEDIA-FIRST")
    assert r.status_code == 201
    body = r.json()
    assert set(body) == set(_sample("bill_payment_screenshot.response"))
    assert body["confirmed_by_screenshot"] is True and body["payment"]["status"] == "pending_check"
    assert body["payment"]["amount"] == b["total"] and body["bill"]["bill_no"] is not None
    assert _stock(client, abc, prods["FN-100"]) == stock0 - 1
    assert body["customer_balance"] == bal0 + b["total"]          # khata Dr only; no credit until Paid
    again = _shot(client, abc, b["id"], media="TEST-MEDIA-FIRST").json()
    assert again["payment"]["id"] == body["payment"]["id"] and again["confirmed_by_screenshot"] is False
    other = _ready_bill(client, abc, phone="+923000000102")
    used = _shot(client, abc, other["id"], media="TEST-MEDIA-FIRST")
    assert used.status_code == 409 and used.json()["error"]["code"] == "screenshot_used"


def test_paid_lowers_the_balance_and_a_second_tap_changes_nothing(client, abc):
    _, custs = _ids(client, abc)
    b = _confirmed(client, abc, phone="+923000000102")
    pay = _shot(client, abc, b["id"]).json()["payment"]
    bal = _balance(client, abc, custs["+923000000102"])
    r = client.post(f"{API}/payments/{pay['id']}/check", headers=abc, json={"result": "paid"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == set(_sample("payment_check.response"))
    assert body["payment"]["status"] == "confirmed" and body["payment"]["checked_at"]
    assert body["bill"]["payment_status"] == "paid" and body["customer_balance"] == bal - b["total"]
    twice = client.post(f"{API}/payments/{pay['id']}/check", headers=abc, json={"result": "paid"}).json()
    assert twice["customer_balance"] == body["customer_balance"]
    flip = client.post(f"{API}/payments/{pay['id']}/check", headers=abc, json={"result": "not_paid"})
    assert flip.status_code == 409 and flip.json()["error"]["code"] == "already_checked"
    paid_again = _shot(client, abc, b["id"])
    assert paid_again.status_code == 409 and paid_again.json()["error"]["code"] == "already_paid"


def test_not_paid_leaves_the_balance(client, abc):
    _, custs = _ids(client, abc)
    b = _confirmed(client, abc, phone="+923000000102")
    pay = _shot(client, abc, b["id"]).json()["payment"]
    bal = _balance(client, abc, custs["+923000000102"])
    r = client.post(f"{API}/payments/{pay['id']}/check", headers=abc, json={"result": "not_paid"}).json()
    assert r["payment"]["status"] == "rejected" and r["customer_balance"] == bal
    assert client.post(f"{API}/payments/{pay['id']}/check", headers=abc, json={"result": "maybe"}).status_code == 422


def test_paid_is_refused_if_cash_came_in_the_meantime(client, abc):
    b = _confirmed(client, abc)
    pay = _shot(client, abc, b["id"]).json()["payment"]
    _pay(client, abc, b["id"], amount=1000, method="cash")
    r = client.post(f"{API}/payments/{pay['id']}/check", headers=abc, json={"result": "paid"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "more_than_due"


def test_screenshot_checks(client, abc, xyz):
    b = _confirmed(client, abc)
    r = _pay(client, abc, b["id"], method="bank_transfer", proof_media_id="TEST-X", amount=5)
    assert r.status_code == 422
    flagged = _draft(client, abc, items=[{"product_id": None, "text": "pankha", "quantity": 1}])
    r = _shot(client, abc, flagged["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "bill_not_confirmed"
    pay = _shot(client, abc, b["id"]).json()["payment"]
    assert client.post(f"{API}/payments/{pay['id']}/check", headers=xyz, json={"result": "paid"}).status_code == 404


def test_free_plan_limit_also_stops_a_screenshot_confirm(client, abc):
    from app.db import engine
    b = _ready_bill(client, abc)
    with engine.begin() as conn:
        used = conn.execute(text("""SELECT count(*) FROM bills b JOIN shops s ON s.id = b.shop_id
                                    WHERE s.name = 'ABC Traders (DEMO)' AND b.bill_no IS NOT NULL
                                      AND b.confirmed_at >= date_trunc('month', now())""")).scalar()
        conn.execute(text("UPDATE shops SET monthly_bill_limit = :n WHERE name = 'ABC Traders (DEMO)'"), {"n": max(used, 1)})
    try:
        r = _shot(client, abc, b["id"])
        assert r.status_code == 409 and r.json()["error"]["code"] == "bill_limit_reached"
        assert client.get(f"{API}/bills/{b['id']}", headers=abc).json()["status"] == "sent"
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE shops SET monthly_bill_limit = 100 WHERE name = 'ABC Traders (DEMO)'"))


# ------------------------------------------------------------------ khata payment (no bill)
def test_khata_payment_without_a_bill(client, abc, xyz):
    _, custs = _ids(client, abc)
    usman = custs["+923000000102"]
    bal = _balance(client, abc, usman)
    r = client.post(f"{API}/customers/{usman}/payments", headers=abc,
                    json={"amount": 1500, "method": "cash", "reference": None})
    assert r.status_code == 201
    body = r.json()
    assert set(body) == set(_sample("customer_payment.response"))
    assert body["payment"]["bill_id"] is None and body["customer_balance"] == bal - 1500
    assert client.post(f"{API}/customers/{usman}/payments", headers=xyz,
                       json={"amount": 1, "method": "cash"}).status_code == 404
    assert client.post(f"{API}/customers/{usman}/payments", headers=abc,
                       json={"amount": 0, "method": "cash"}).status_code == 422


# ------------------------------------------------------------------ delivery
def test_deliver_only_once_and_only_confirmed(client, abc, xyz):
    sent = _ready_bill(client, abc)
    r = client.post(f"{API}/bills/{sent['id']}/deliver", headers=abc)
    assert r.status_code == 409 and r.json()["error"]["code"] == "bill_not_confirmed"
    b = _confirmed(client, abc)
    assert client.post(f"{API}/bills/{b['id']}/deliver", headers=xyz).status_code == 404
    r = client.post(f"{API}/bills/{b['id']}/deliver", headers=abc)
    assert r.status_code == 200 and r.json()["is_delivered"] is True and r.json()["delivered_at"]
    assert set(r.json()) == set(_sample("bill_deliver.response"))
    again = client.post(f"{API}/bills/{b['id']}/deliver", headers=abc)
    assert again.status_code == 409 and again.json()["error"]["code"] == "already_delivered"
    assert client.get(f"{API}/bills?delivered=true", headers=abc).json()["total"] >= 1


# ------------------------------------------------------------------ reminder link
def test_reminder_link_uses_sarabs_words(client, abc):
    _, custs = _ids(client, abc)
    bilal = custs["+923000000101"]
    _confirmed(client, abc)
    r = client.get(f"{API}/customers/{bilal}/reminder-link", headers=abc)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == set(_sample("customer_reminder_link.response"))
    assert body["wa_me_link"].startswith("https://wa.me/923000000101?text=")
    assert unquote(body["wa_me_link"].split("?text=", 1)[1]) == body["text"]
    assert "Bilal Ahmed (DEMO)" in body["text"] and "ABC Traders (DEMO)" in body["text"]
    try:
        from bot.messages import REMINDER_LINK_TEXT
        assert body["text"].startswith(REMINDER_LINK_TEXT.split("{name}")[0])
    except ImportError:
        pass


def test_reminder_link_refused_when_nothing_due_or_no_phone(client, abc, xyz):
    new = client.post(f"{API}/customers", headers=abc, json={"name": "Paid Up (DEMO)", "phone": "+923000000555"}).json()
    r = client.get(f"{API}/customers/{new['id']}/reminder-link", headers=abc)
    assert r.status_code == 409 and r.json()["error"]["code"] == "nothing_due"
    prods, _ = _ids(client, abc)
    no_phone = client.post(f"{API}/customers", headers=abc, json={"name": "Counter Udhaar (DEMO)"}).json()
    b = _draft(client, abc, customer_id=no_phone["id"],
               items=[{"product_id": prods["FN-100"], "text": "fan", "quantity": 1, "match_confidence": 1}])
    client.post(f"{API}/bills/{b['id']}/confirm", headers=abc)
    r = client.get(f"{API}/customers/{no_phone['id']}/reminder-link", headers=abc)
    assert r.status_code == 409 and r.json()["error"]["code"] == "customer_no_phone"
    assert client.get(f"{API}/customers/{new['id']}/reminder-link", headers=xyz).status_code == 404
