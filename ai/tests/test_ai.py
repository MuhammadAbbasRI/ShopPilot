"""Tests for the AI part: parser (Groq is replaced by a fake), matcher (against the 200-item
catalogue and 100 test orders), and the bot's small text helpers. No network, no database."""
import json
from pathlib import Path

import pytest

import ai.parser as parser
from ai.matcher import Customer, Product, find_customer, match_item, norm
from ai.parser_schema import OrderItem

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = json.loads((ROOT / "ai/parser_examples.json").read_text(encoding="utf-8"))["examples"]


# ------------------------------------------------------------------------------------------------
# Parser
# ------------------------------------------------------------------------------------------------
def test_prompt_has_every_example():
    prompt = parser.system_prompt()
    for ex in EXAMPLES:
        assert ex["message"] in prompt


def test_parse_returns_the_model_answer(monkeypatch):
    ex = EXAMPLES[0]
    monkeypatch.setattr(parser, "chat_json", lambda system, user: ex["expected"])
    got = parser.parse_message(ex["message"])
    assert got.model_dump(mode="json") == ex["expected"]


def test_parse_retries_once_after_a_bad_answer(monkeypatch):
    answers = [{"intent": "order", "items": [{"wrong_key": 1}]}, EXAMPLES[1]["expected"]]
    monkeypatch.setattr(parser, "chat_json", lambda system, user: answers.pop(0))
    assert parser.parse_message(EXAMPLES[1]["message"]).intent.value == "order"


def test_parse_gives_up_after_two_bad_answers(monkeypatch):
    monkeypatch.setattr(parser, "chat_json", lambda system, user: {"intent": "dance"})
    with pytest.raises(parser.ParserError):
        parser.parse_message("hello")


def test_empty_message_is_unknown_without_calling_groq(monkeypatch):
    monkeypatch.setattr(parser, "chat_json", lambda *a: pytest.fail("Groq should not be called"))
    assert parser.parse_message("   ").intent.value == "unknown"


def test_khata_answer_never_keeps_items(monkeypatch):
    monkeypatch.setattr(parser, "chat_json", lambda s, u: {
        "intent": "khata_query", "customer_name": "Kamran", "payment": None, "note": None,
        "items": [{"text": "x", "item": "x", "brand": None, "model": None, "details": [], "quantity": 1,
                   "unit": None}]})
    assert parser.parse_message("Kamran ka khata").items == []


# ------------------------------------------------------------------------------------------------
# Matcher
# ------------------------------------------------------------------------------------------------
def test_norm_unifies_common_spellings():
    assert norm("Samsung 25 watt typc ADAPTER") == "samsung 25w type-c charger"
    assert norm("USB-C") == "type-c"


PRODUCTS = [
    Product(1, "Samsung EP-TA800 25W Type-C Charger", "EP-TA800", brand="Samsung", category="Charger",
            aliases=["Samsung 25W charger"]),
    Product(2, "Samsung EP-TA845 45W Type-C Charger", "EP-TA845", brand="Samsung", category="Charger"),
    Product(3, "Samsung Type-C Data Cable 1m", "EP-DA705", brand="Samsung", category="Data Cable"),
    Product(4, "Beta WM-140A Automatic Washing Machine", "WM-140A", brand="Beta", category="Washing Machine"),
]


def item(**kw):
    base = {"text": kw.get("text", "x"), "item": "charger", "brand": None, "model": None, "details": [],
            "quantity": 1, "unit": None}
    base.update(kw)
    return OrderItem(**base)


def test_exact_product_is_matched_and_not_flagged():
    m = match_item(item(text="2 Samsung 25W charger", brand="Samsung", details=["25W"], quantity=2), PRODUCTS)
    assert m.product_id == 1 and not m.needs_review


def test_kind_must_fit_charger_is_not_a_cable():
    m = match_item(item(text="Samsung typc cable", item="data cable", brand="Samsung", details=["Type-C"]), PRODUCTS)
    assert m.product_id == 3


def test_model_code_wins():
    m = match_item(item(text="Beta 140 automatic", item="automatic", brand="Beta", model="140"), PRODUCTS)
    assert m.product_id == 4


def test_unknown_item_has_no_product():
    m = match_item(item(text="pedestal pankha", item="fan", details=["pedestal"]), PRODUCTS)
    assert m.product_id is None and m.needs_review


def test_same_name_customers_are_asked_not_guessed():
    people = [Customer(1, "Kamran Raza", "Gulberg"), Customer(2, "Kamran Butt", "Hall Road"),
              Customer(3, "Sana Iqbal", "Johar Town")]
    assert find_customer("Kamran", people).customer is None
    assert len(find_customer("Kamran", people).choices) == 2
    assert find_customer("Kamran Raza", people).customer.id == 1
    assert find_customer("Kamran Hall Road", people).customer.id == 2
    assert find_customer("Mohsin", people).customer is None


def test_100_test_orders_score():
    """The matcher on the real catalogue and test orders: keep it from getting worse."""
    import ai.eval_matcher as ev

    products, people = ev.catalogue(), ev.customers()
    by_id = {p.id: p for p in products}
    orders = json.loads((ROOT / "docs/test_data/test_orders.json").read_text(encoding="utf-8"))["orders"]
    ok = total = 0
    for o in orders:
        for it, want in zip(o["expected"].get("items", []), o.get("item_matches", [])):
            total += 1
            m = match_item(OrderItem(**it), products)
            got = by_id[m.product_id].display_name if m.product_id else None
            ok += (got == want["match"] and not m.needs_review) if want["match"] else (got is None or m.needs_review)
    assert ok / total >= 0.90, f"{ok}/{total}"
    assert people


# ------------------------------------------------------------------------------------------------
# Bot helpers
# ------------------------------------------------------------------------------------------------
def test_name_helpers():
    from bot.shop_flow import clean_name, looks_like_name

    assert clean_name("kamran bhai") == "Kamran"
    assert clean_name("sana baji ke liye") == "Sana"
    assert looks_like_name("Bilal Model Town")
    assert not looks_like_name("2 Samsung charger aur 3 cable")


def test_bill_summary_marks_unknown_items():
    from ai.parser_schema import ParsedMessage
    from bot.shop_flow import bill_summary

    bill = {"id": 7, "customer": {"name": "Sana Iqbal"}, "discount_total": 0, "total": 3500.0, "lines": [
        {"line_no": 1, "product_id": 1, "description": "Samsung 25W Charger", "quantity": 1,
         "line_total": 3500.0, "needs_review": False},
        {"line_no": 2, "product_id": None, "description": "pedestal pankha", "quantity": 1,
         "line_total": 0, "needs_review": True}]}
    text = bill_summary(bill, ParsedMessage(intent="order", payment="credit"))
    assert "Sana Iqbal" in text and "Rs 3,500" in text and "pedestal pankha" in text and "Udhaar" in text


# ------------------------------------------------------------------------------------------------
# /demo page API (shop flow replaced by a fake: no database)
# ------------------------------------------------------------------------------------------------
@pytest.fixture
def demo_client(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import bot.shop_flow as flow
    from bot.demo import router

    monkeypatch.setenv("DEMO_PASSWORD", "code-for-tests")
    monkeypatch.setattr(flow, "handle", lambda sender, text, source: [
        flow.Reply(text=f"{sender}:{source}:{text}"), flow.Reply(pdf=b"%PDF-1.7 test", filename="invoice_ref_9.pdf")])
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_demo_needs_the_access_code(demo_client):
    r = demo_client.post("/demo/api/message", json={"session": "abcd1234", "text": "help"})
    assert r.status_code == 401
    r = demo_client.post("/demo/api/message", json={"session": "abcd1234", "text": "help"},
                         headers={"X-Demo-Key": "wrong"})
    assert r.status_code == 401


def test_demo_message_returns_text_and_a_pdf_link(demo_client):
    r = demo_client.post("/demo/api/message", json={"session": "ab-cd 1234", "text": "2 charger"},
                         headers={"X-Demo-Key": "code-for-tests"})
    assert r.status_code == 200
    text, pdf = r.json()["replies"]
    assert text["text"] == "demo-abcd1234:whatsapp_text:2 charger"
    got = demo_client.get(pdf["url"])
    assert got.status_code == 200 and got.content.startswith(b"%PDF")


def test_demo_page_loads(demo_client):
    r = demo_client.get("/demo")
    assert r.status_code == 200 and "ShopPilot" in r.text


# ------------------------------------------------------------------------------------------------
# Who may use the WhatsApp bot
# ------------------------------------------------------------------------------------------------
def test_allowed_numbers_from_the_setting(monkeypatch):
    from bot.shop_flow import is_allowed

    monkeypatch.setenv("BOT_ALLOWED_NUMBERS", "923001112233, +92 300 4445566")
    assert is_allowed("923001112233") and is_allowed("923004445566")


def test_stranger_gets_one_reply_a_day():
    from bot.shop_flow import NOT_ALLOWED_REPLY, not_allowed_reply

    assert not_allowed_reply("923009998877") == NOT_ALLOWED_REPLY
    assert not_allowed_reply("923009998877") is None


def test_daily_limit_per_number(monkeypatch):
    from bot.shop_flow import LIMIT_REPLY, use_daily_limit

    monkeypatch.setenv("BOT_ALLOWED_NUMBERS", "923001112233,923004445566:2")
    assert use_daily_limit("923001112233") == (True, None)           # no limit
    assert use_daily_limit("923004445566") == (True, None)
    assert use_daily_limit("923004445566") == (True, None)
    assert use_daily_limit("923004445566") == (False, LIMIT_REPLY.format(limit=2))
    assert use_daily_limit("923004445566") == (False, None)          # told once only
