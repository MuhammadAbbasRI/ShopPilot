"""Small helpers used everywhere."""
import re
from decimal import Decimal

PHONE_RE = re.compile(r"^\+[1-9][0-9]{7,14}$")


def money(v):
    """Money goes out as a NUMBER in rupees (288000.0), never as text, as the API list says."""
    return None if v is None else float(v)


def normalize_phone(raw: str | None) -> str | None:
    """Turn the ways Pakistanis write numbers into one format: +923001234567.

    '0300-1234567' -> '+923001234567'      '+92 300 1234567' -> '+923001234567'
    '00923001234567' -> '+923001234567'    '923001234567' -> '+923001234567'
    Raises ValueError if it still does not look like a phone number.
    """
    if raw is None:
        return None
    s = re.sub(r"[\s\-().]", "", str(raw))
    if s == "":
        return None
    if s.startswith("+"):
        s = "+" + s[1:]
    elif s.startswith("00"):
        s = "+" + s[2:]
    elif s.startswith("92") and len(s) == 12:
        s = "+" + s
    elif s.startswith("0"):
        s = "+92" + s[1:]
    if not PHONE_RE.match(s):
        raise ValueError("Phone must look like +923001234567")
    return s


def page_info(page: int, page_size: int) -> tuple[int, int]:
    """Limit and offset for a page. page starts at 1; page_size is 1 to 100."""
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    return page_size, (page - 1) * page_size


def months_text(m: int) -> str:
    if m % 12 == 0:
        y = m // 12
        return f"{y} year" + ("s" if y != 1 else "")
    return f"{m} months"


def warranty_text(general_months, parts) -> str | None:
    """Warranty rule -> words for the bill: '1 year; motor 5 years; PCB kit 2 years'."""
    pieces = []
    if general_months:
        pieces.append(months_text(general_months))
    for p in parts or []:
        pieces.append(f"{p['part']} {months_text(p['months'])}")
    if not pieces:
        return None
    text = "; ".join(pieces)
    return text[0].upper() + text[1:]


def to_decimal(v) -> Decimal:
    return v if isinstance(v, Decimal) else Decimal(str(v))
