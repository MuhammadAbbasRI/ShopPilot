"""
pdf/preview.py - make sample invoice PDFs from Ali's sample bills, one for every status.

Run from the repo root:   py -m pdf.preview
The PDFs go to pdf/out/ (not pushed). Open them on your phone to check the Urdu.
"""
import copy
import json
from pathlib import Path

from pdf.invoice import make_invoice_pdf

SAMPLES = Path(__file__).parent / "samples"
OUT = Path(__file__).parent / "out"


def load(name: str) -> dict:
    return json.loads((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def sample_bills() -> dict[str, dict]:
    """One sample bill per status (Ali's samples; 'expired' and 'partly paid' are made from them)."""
    confirmed = load("bill_get")
    expired = copy.deepcopy(load("bill_send"))
    expired["status"] = "expired"
    partly_paid = copy.deepcopy(confirmed)
    partly_paid["payments"] = partly_paid["payments"][:1]
    partly_paid["paid"] = partly_paid["payments"][0]["amount"]
    partly_paid["due"] = partly_paid["total"] - partly_paid["paid"]
    partly_paid["is_delivered"] = False
    no_tax = copy.deepcopy(load("bill_send"))
    no_tax["show_tax"] = False
    return {
        "confirmed": confirmed,
        "confirmed_partly_paid": partly_paid,
        "sent": load("bill_send"),
        "sent_no_tax": no_tax,
        "draft": load("draft_bill"),
        "expired": expired,
        "cancelled": load("bill_cancel"),
    }


def sample_shop() -> dict:
    return load("shop_get")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    shop = sample_shop()
    for name, bill in sample_bills().items():
        path = OUT / f"invoice_{name}.pdf"
        path.write_bytes(make_invoice_pdf(bill, shop))
        print(f"{path}  ({path.stat().st_size // 1024} KB)")
