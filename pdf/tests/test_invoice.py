"""
Tests for pdf/invoice.py. Run from the repo root:   py -m pytest
The PDF tests need WeasyPrint's Pango library; on a laptop without it they are skipped (see pdf/README.md).
GitHub Actions always has it, so they always run there.
"""
import copy
import re
import zlib

import pytest

from pdf.invoice import invoice_context, invoice_html, make_invoice_pdf, qty, rs, when
from pdf.preview import sample_bills, sample_shop

BILLS = sample_bills()
SHOP = sample_shop()


def weasyprint_ready() -> bool:
    try:
        import weasyprint  # noqa: F401
        return True
    except OSError:  # Pango is missing on this laptop
        return False


needs_pdf = pytest.mark.skipif(not weasyprint_ready(), reason="Pango not installed (see pdf/README.md)")


# --- small helpers -------------------------------------------------------------------------------
def test_money_quantity_and_time_formats():
    assert rs(288000) == "288,000" and rs(45762.71) == "45,762.71" and rs(None) == "0"
    assert qty(2.0) == "2" and qty(1.5) == "1.5"
    assert when("2026-12-07T11:30:00+05:00") == "7 Dec 2026, 11:30 am"
    assert when("2026-12-07T17:40:00+05:00") == "7 Dec 2026, 5:40 pm"
    assert when("2026-12-07T00:05:00+05:00") == "7 Dec 2026, 12:05 am"
    assert when(None) == ""


# --- one test per status (Ali's design v1.2, section 14) ----------------------------------------
def test_confirmed_bill_has_number_payments_and_paid_in_full():
    c = invoice_context(BILLS["confirmed"], SHOP)
    assert c["number_en"] == "Bill No. 1"
    assert c["show_paid"] and c["due"] == "0" and c["money_state"][0] == "Paid in full"
    assert [p["amount"] for p in c["payments"]] == ["250,000", "38,000"]
    assert c["payment_details"] == []  # nothing left to pay
    assert c["mark"] is None


def test_partly_paid_bill_shows_how_to_pay():
    c = invoice_context(BILLS["confirmed_partly_paid"], SHOP)
    assert c["money_state"][0] == "Partly paid" and c["due"] == "38,000"
    assert [d["account_number"] for d in c["payment_details"]] == ["DEMO-0000-0001", "DEMO-JC-0001"]


def test_sent_bill_uses_ref_not_bill_number():
    html = invoice_html(BILLS["sent"], SHOP)
    assert "Ref 3" in html and "Bill No." not in html
    assert "Not confirmed yet" in html
    assert "Valid until 8 Dec 2026, 6:12 pm" in html
    assert "DEMO-0000-0001" in html and "DEMO-JC-0001" in html  # payment details from GET /shop
    assert "Paid <span" not in html  # no paid/due lines before Confirm


def test_draft_has_watermark_and_flags_unmatched_items():
    c = invoice_context(BILLS["draft"], SHOP)
    assert c["mark"] == "DRAFT" and c["number_en"] == "Ref 3"
    assert c["payment_details"] == []  # a draft is only for the shopkeeper
    review = [line for line in c["lines"] if line["needs_review"]]
    assert len(review) == 1 and review[0]["price"] == "" and review[0]["amount"] == ""
    assert "Not matched to a product yet" in invoice_html(BILLS["draft"], SHOP)


def test_expired_and_cancelled_are_stamped():
    expired = invoice_context(BILLS["expired"], SHOP)
    assert expired["mark"] == "EXPIRED" and expired["payment_details"] == [] and expired["valid_until"] == ""
    cancelled = invoice_context(BILLS["cancelled"], SHOP)
    assert cancelled["mark"] == "CANCELLED" and cancelled["number_en"] == "Bill No. 2"
    assert cancelled["cancel_reason"] == "Customer changed mind (DEMO)"
    assert cancelled["payments"][0]["state_en"] == "Being checked"


# --- rules ---------------------------------------------------------------------------------------
def test_tax_line_only_when_show_tax_is_true():
    with_tax = invoice_html(BILLS["sent"], SHOP)
    assert "Includes sales tax" in with_tax and "18,254.24" in with_tax
    without = invoice_html(BILLS["sent_no_tax"], SHOP)
    assert "Includes sales tax" not in without and "18,254.24" not in without


def test_urdu_labels_are_on_the_invoice():
    html = invoice_html(BILLS["confirmed"], SHOP)
    for word in ("بل نمبر", "کل رقم", "وارنٹی", "تصدیق شدہ", "باقی"):
        assert word in html


def test_names_typed_by_shopkeepers_cannot_break_the_page():
    bill = copy.deepcopy(BILLS["sent"])
    bill["customer"]["name"] = '<script>alert("x")</script> Ali & Sons'
    html = invoice_html(bill, SHOP)
    assert "<script>" not in html and "&lt;script&gt;" in html and "Ali &amp; Sons" in html


def test_bill_own_payment_details_win_over_shop():
    bill = copy.deepcopy(BILLS["sent"])
    bill["shop"]["payment_details"] = [{"method": "easypaisa", "account_title": "Old", "account_number": "OLD-1"}]
    c = invoice_context(bill, SHOP)
    assert [d["account_number"] for d in c["payment_details"]] == ["OLD-1"]
    assert c["payment_details"][0]["label_en"] == "Easypaisa"


def test_walk_in_customer_without_phone():
    bill = copy.deepcopy(BILLS["confirmed"])
    bill["customer"] = None
    assert "Walk-in customer" in invoice_html(bill, SHOP)


# --- the real PDF --------------------------------------------------------------------------------
def unpacked(pdf: bytes) -> bytes:
    """The PDF with its compressed parts unpacked, so font names and page counts can be read."""
    parts = [pdf]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf, flags=re.S):
        try:
            parts.append(zlib.decompress(match.group(1)))
        except zlib.error:
            pass
    return b"\n".join(parts)


@needs_pdf
@pytest.mark.parametrize("name", sorted(BILLS))
def test_every_sample_makes_a_one_page_pdf_with_embedded_fonts(name):
    pdf = make_invoice_pdf(BILLS[name], SHOP)
    assert pdf.startswith(b"%PDF")
    assert 5_000 < len(pdf) < 200_000  # small enough for WhatsApp
    inside = unpacked(pdf)
    assert b"Noto-Nastaliq-Urdu" in inside and b"Noto-Sans" in inside  # fonts travel inside the PDF
    assert re.search(rb"/Count 1\b", inside)  # every sample fits on one page
