"""
pdf/invoice.py - the invoice PDF in English and Urdu.
Owner: Abdul Hannan (WBS task "PDF bill", Week 2).

HOW TO USE
    from pdf.invoice import make_invoice_pdf
    pdf_bytes = make_invoice_pdf(bill, shop)
        bill = the answer of GET /bills/{id}   (sample: pdf/samples/bill_get.json)
        shop = the answer of GET /shop         (sample: pdf/samples/shop_get.json), for payment details

One PDF for every bill status (Ali's design v1.2, section 14):
    draft      DRAFT watermark, "Ref <id>" instead of a bill number
    sent       "Ref <id>", "Not confirmed yet", payment details, valid-until time
               (a draft has no payment details: it is only for the shopkeeper to check)
    confirmed  bill number, paid / due, payments received, payment details while money is due
    expired    EXPIRED stamp
    cancelled  CANCELLED stamp and the reason
The "includes sales tax" line prints only when bill["show_tax"] is true.

Fonts are inside pdf/fonts and are embedded in every PDF, so Urdu joins correctly on any phone.
"""
import os
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

HERE = Path(__file__).parent

# Windows laptops: WeasyPrint needs the Pango DLLs from MSYS2 (see pdf/README.md).
_MSYS2_BIN = Path(r"C:\msys64\ucrt64\bin")
if os.name == "nt" and "WEASYPRINT_DLL_DIRECTORIES" not in os.environ and _MSYS2_BIN.exists():
    os.environ["WEASYPRINT_DLL_DIRECTORIES"] = str(_MSYS2_BIN)

_env = Environment(
    loader=FileSystemLoader(HERE / "templates"),
    autoescape=select_autoescape(["html"]),  # names typed by shopkeepers can never break the page
    trim_blocks=True,
    lstrip_blocks=True,
)

# English and Urdu words used on the invoice. Change the words here, not in the template.
STATUS = {
    "draft": {"en": "Draft: not sent to the customer yet", "ur": "مسودہ: ابھی گاہک کو نہیں بھیجا گیا",
              "mark": "DRAFT", "kind": "draft"},
    "sent": {"en": "Not confirmed yet. Please tap Confirm in WhatsApp.",
             "ur": "ابھی تصدیق نہیں ہوئی۔ واٹس ایپ میں Confirm دبائیں۔", "kind": "waiting"},
    "confirmed": {"en": "Confirmed", "ur": "تصدیق شدہ", "kind": "ok"},
    "expired": {"en": "This invoice has expired. Ask the shop for a new one.",
                "ur": "اس بل کی میعاد ختم ہو گئی ہے۔ دکان سے نیا بل منگوائیں۔", "mark": "EXPIRED", "kind": "stop"},
    "cancelled": {"en": "This bill was cancelled.", "ur": "یہ بل منسوخ ہو گیا ہے۔", "mark": "CANCELLED", "kind": "stop"},
}
METHODS = {
    "bank_transfer": ("Bank transfer", "بینک ٹرانسفر"),
    "jazzcash": ("JazzCash", "جاز کیش"),
    "easypaisa": ("Easypaisa", "ایزی پیسہ"),
    "cash": ("Cash", "نقد"),
}
PAYMENT_STATES = {
    "confirmed": ("Received", "وصول شدہ"),
    "pending_check": ("Being checked", "چیک ہو رہی ہے"),
    "rejected": ("Not received", "وصول نہیں ہوئی"),
}


def rs(amount) -> str:
    """Rupees: 288000 -> '288,000', 45762.71 -> '45,762.71'."""
    amount = float(amount or 0)
    return f"{amount:,.0f}" if amount.is_integer() else f"{amount:,.2f}"


def qty(value) -> str:
    """Quantity: 2.0 -> '2', 1.5 -> '1.5'."""
    value = float(value or 0)
    return f"{value:.0f}" if value.is_integer() else f"{value:g}"


def when(iso: str | None) -> str:
    """'2026-12-07T11:30:00+05:00' -> '7 Dec 2026, 11:30 am' (the time stays in the shop's time zone)."""
    if not iso:
        return ""
    t = datetime.fromisoformat(iso)
    hour = t.hour % 12 or 12
    return f"{t.day} {t:%b %Y}, {hour}:{t:%M} {'am' if t.hour < 12 else 'pm'}"


def _payment_details(bill: dict, shop: dict | None) -> list[dict]:
    """The bill's own copy if the backend adds one later, else the shop's current details."""
    details = (bill.get("shop") or {}).get("payment_details")
    if details is None and shop:
        details = shop.get("payment_details")
    out = []
    for d in details or []:
        en, ur = METHODS.get(d.get("method"), (str(d.get("method", "")).replace("_", " ").title(), ""))
        out.append({**d, "label_en": en, "label_ur": ur})
    return out


def invoice_context(bill: dict, shop: dict | None = None) -> dict:
    """Everything the template needs, worked out from the bill. Kept separate so it is easy to test."""
    status = bill.get("status", "draft")
    info = STATUS.get(status, STATUS["draft"])
    total = float(bill.get("total") or 0)
    paid = float(bill.get("paid") or 0)
    due = float(bill["due"]) if bill.get("due") is not None else total - paid
    shop_head = {**(shop or {}), **(bill.get("shop") or {})}  # the bill's copy wins

    if status == "confirmed":
        if due <= 0:
            money_state = ("Paid in full", "مکمل ادائیگی ہو گئی", "ok")
        elif paid > 0:
            money_state = ("Partly paid", "جزوی ادائیگی", "waiting")
        else:
            money_state = ("Not paid yet", "ابھی ادائیگی نہیں ہوئی", "waiting")
    else:
        money_state = None

    payments = []
    for p in bill.get("payments") or []:
        m_en, m_ur = METHODS.get(p.get("method"), (str(p.get("method", "")), ""))
        s_en, s_ur = PAYMENT_STATES.get(p.get("status"), (str(p.get("status", "")), ""))
        payments.append({"date": when(p.get("received_at")), "method_en": m_en, "method_ur": m_ur,
                         "state_en": s_en, "state_ur": s_ur, "amount": rs(p.get("amount")),
                         "counted": p.get("status") == "confirmed"})

    lines = []
    for line in bill.get("lines") or []:
        review = bool(line.get("needs_review"))
        lines.append({
            "no": line.get("line_no"),
            "description": line.get("description") or "",
            "qty": qty(line.get("quantity")),
            "unit": line.get("unit") or "",
            "price": "" if review else rs(line.get("unit_price")),
            "amount": "" if review else rs(line.get("line_total")),
            "discount_pct": qty(line.get("discount_pct")) if line.get("discount_pct") else "",
            "discount": rs(line.get("discount_amount")) if float(line.get("discount_amount") or 0) > 0 else "",
            "warranty": line.get("warranty_text") or "",
            "needs_review": review,
        })

    number = bill.get("bill_no")
    return {
        "status": status,
        "status_en": info["en"],
        "status_ur": info["ur"],
        "status_kind": info["kind"],
        "mark": info.get("mark"),
        "number_en": f"Bill No. {number}" if number else f"Ref {bill.get('id')}",
        "number_ur": "بل نمبر" if number else "حوالہ نمبر",
        "date": when(bill.get("confirmed_at") or bill.get("sent_at") or bill.get("created_at")),
        "valid_until": when(bill.get("expires_at")) if status == "sent" else "",
        "confirmed_at": when(bill.get("confirmed_at")) if status == "confirmed" else "",
        "delivered_at": when(bill.get("delivered_at")) if bill.get("is_delivered") and status == "confirmed" else "",
        "cancelled_at": when(bill.get("cancelled_at")) if status == "cancelled" else "",
        "cancel_reason": bill.get("cancel_reason") if status == "cancelled" else "",
        "shop": shop_head,
        "customer": bill.get("customer") or {},
        "lines": lines,
        "subtotal": rs(bill.get("subtotal")),
        "discount_total": rs(bill.get("discount_total")) if float(bill.get("discount_total") or 0) > 0 else "",
        "total": rs(total),
        "show_tax": bool(bill.get("show_tax")),
        "tax": rs(bill.get("tax_included")),
        "show_paid": status == "confirmed",
        "paid": rs(paid),
        "due": rs(max(due, 0)),
        "money_state": money_state,
        "payments": payments,
        # Payment details only on invoices the customer has, while money is still due.
        "payment_details": _payment_details(bill, shop) if status in ("sent", "confirmed") and due > 0 else [],
        "has_review_lines": any(l["needs_review"] for l in lines),
        "is_demo": bool((shop or {}).get("is_demo")) or "(DEMO)" in str(shop_head.get("name", "")),
    }


def invoice_html(bill: dict, shop: dict | None = None) -> str:
    return _env.get_template("invoice.html").render(**invoice_context(bill, shop))


def make_invoice_pdf(bill: dict, shop: dict | None = None) -> bytes:
    """The invoice PDF as bytes, ready to save, send on WhatsApp or return from the API."""
    from weasyprint import CSS, HTML  # imported here so the rest works on laptops without Pango
    from weasyprint.text.fonts import FontConfiguration

    fonts = FontConfiguration()
    css = CSS(filename=str(HERE / "templates" / "invoice.css"), font_config=fonts)
    return HTML(string=invoice_html(bill, shop), base_url=str(HERE)).write_pdf(stylesheets=[css], font_config=fonts)
