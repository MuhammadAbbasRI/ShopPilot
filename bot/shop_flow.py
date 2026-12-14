"""
bot/shop_flow.py - what the bot does with one message from a shopkeeper.

    text / voice transcript -> Parser (ai/parser.py) -> by intent:
      order          -> Customer finder + Product matcher (ai/matcher.py) -> POST /orders logic
                        -> draft bill -> reply with the lines and total, plus the invoice PDF
      khata_query    -> the customer's balance
      stock_query    -> the product's stock
      mark_delivered -> the customer's latest confirmed bill marked delivered
      unknown        -> help

It calls the backend's own functions in the same process (no HTTP), always as a user of the
sender's shop, so every query stays inside that shop. Everything here is synchronous; the webhook
runs it in a worker thread.
"""
import os
import re
import time
from dataclasses import dataclass, field

from bot.messages import HELP_WORDS, CANCEL_WORDS, is_word, msg, rs

# A sender who is not a saved shop user is treated as this demo shop (prototype only).
DEMO_SHOP = os.getenv("BOT_DEMO_SHOP", "ABC Traders (DEMO)")
PENDING_MINUTES = 30
GREETINGS = {"hi", "hello", "salam", "assalam o alaikum", "aoa", "assalamualaikum", "hey"}


@dataclass
class Reply:
    text: str | None = None
    pdf: bytes | None = None
    filename: str | None = None


@dataclass
class Pending:
    """An order waiting for the customer's name, or for the shopkeeper to pick one customer."""
    parsed: object
    order_text: str
    source: str
    wa_message_id: str | None
    choices: list = field(default_factory=list)
    at: float = field(default_factory=time.time)


PENDING: dict[str, Pending] = {}

# Who may use the bot: numbers in BOT_ALLOWED_NUMBERS and every active shop user saved in the database.
# BOT_ALLOWED_NUMBERS is comma separated; ":N" after a number allows N messages a day (Pakistan time):
#     BOT_ALLOWED_NUMBERS=923074818656,923001112233:30      (first: no limit, second: 30 a day)
# Anyone else gets NOT_ALLOWED_REPLY at most once a day, and no AI runs for them.
# The daily counts live in memory, so a server restart starts them again from 0.
NOT_ALLOWED_REPLY = ("Assalam o Alaikum! Ye ShopPilot ka number hai. Abhi ye sirf registered dukaandaron ke liye hai. "
                     "Agar aap dukaandar hain to apni dukaan se rabta karein.")
NOT_ALLOWED_GAP_HOURS = 24
_NOT_ALLOWED_SENT: dict[str, float] = {}


def _digits(number: str) -> str:
    return "".join(ch for ch in (number or "") if ch.isdigit())


def allowed_numbers() -> dict[str, int | None]:
    """{number: daily limit or None} from BOT_ALLOWED_NUMBERS."""
    out: dict[str, int | None] = {}
    for part in os.getenv("BOT_ALLOWED_NUMBERS", "").split(","):
        number, _, limit = part.partition(":")
        if _digits(number):
            out[_digits(number)] = int(_digits(limit)) if _digits(limit) else None
    return out


def is_allowed(sender: str) -> bool:
    """True for a number in BOT_ALLOWED_NUMBERS or an active shop user (users.phone)."""
    number = _digits(sender)
    if number in allowed_numbers():
        return True
    from sqlalchemy import text

    from backend.app.db import engine

    with engine.begin() as conn:
        return conn.execute(text("""SELECT 1 FROM users u JOIN shops s ON s.id = u.shop_id
                                    WHERE u.phone = :p AND u.is_active AND s.is_active"""),
                            {"p": "+" + number}).first() is not None


LIMIT_REPLY = "Aaj ke {limit} messages poore ho gaye. Kal dobara bhejein."
_COUNTS: dict[tuple[str, str], int] = {}


def _today() -> str:
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) + timedelta(hours=5)).strftime("%Y-%m-%d")    # Pakistan time


def use_daily_limit(sender: str) -> tuple[bool, str | None]:
    """Count one message. (True, None) = go on. (False, reply or None) = over today's limit."""
    number = _digits(sender)
    limit = allowed_numbers().get(number)
    if limit is None:
        return True, None
    key = (number, _today())
    _COUNTS[key] = _COUNTS.get(key, 0) + 1
    for old in [k for k in _COUNTS if k[1] != key[1]]:          # forget earlier days
        _COUNTS.pop(old, None)
    if _COUNTS[key] <= limit:
        return True, None
    return False, (LIMIT_REPLY.format(limit=limit) if _COUNTS[key] == limit + 1 else None)


def not_allowed_reply(sender: str) -> str | None:
    """The polite answer for a stranger, or None if they already got it in the last 24 hours."""
    number = _digits(sender)
    last = _NOT_ALLOWED_SENT.get(number)
    if last is not None and time.time() - last < NOT_ALLOWED_GAP_HOURS * 3600:
        return None
    _NOT_ALLOWED_SENT[number] = time.time()
    return NOT_ALLOWED_REPLY


# ------------------------------------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------------------------------------
def handle(sender: str, message: str, *, source: str = "whatsapp_text",
           wa_message_id: str | None = None) -> list[Reply]:
    from backend.app.db import engine

    message = (message or "").strip()
    if not message:
        return [Reply(msg("ORDER_NO_ITEMS"))]
    if is_word(message, HELP_WORDS) or is_word(message, GREETINGS):
        return [Reply(msg("HELP_SHOPKEEPER"))]

    pending = PENDING.get(sender)
    if pending and time.time() - pending.at > PENDING_MINUTES * 60:
        PENDING.pop(sender, None)
        pending = None
    if pending:
        if is_word(message, CANCEL_WORDS):
            PENDING.pop(sender, None)
            return [Reply(msg("ORDER_CANCELLED"))]
        if pending.choices:
            if message.strip().isdigit():
                n = int(message.strip())
                if 1 <= n <= len(pending.choices):
                    PENDING.pop(sender, None)
                    with engine.begin() as conn:
                        user = shop_user(conn, sender)
                        return make_bill(conn, user, pending, customer_id=pending.choices[n - 1].id)
                return [Reply(f"1 se {len(pending.choices)} tak number likhein, ya 'cancel'.")]
            PENDING.pop(sender, None)              # anything else: a new message, the old question is dropped
        elif looks_like_name(message):
            PENDING.pop(sender, None)
            pending.parsed.customer_name = clean_name(message)
            with engine.begin() as conn:
                user = shop_user(conn, sender)
                return order_with_customer(conn, user, sender, pending)

    from ai.parser import ParserError, parse_message
    try:
        parsed = parse_message(message)
    except ParserError:
        return [Reply("Abhi message samajh nahi saka (AI se rabta nahi hua). Thori der baad dobara bhejein.")]

    with engine.begin() as conn:
        user = shop_user(conn, sender)
        intent = parsed.intent.value
        if intent == "order":
            if not parsed.items:
                return [Reply(msg("ORDER_NO_ITEMS"))]
            PENDING.pop(sender, None)              # a new order replaces one still waiting for a name
            p = Pending(parsed=parsed, order_text=message, source=source, wa_message_id=wa_message_id)
            if not parsed.customer_name:
                PENDING[sender] = p
                return [Reply(msg("ORDER_RECEIVED_ASK_NAME"))]
            return order_with_customer(conn, user, sender, p)
        if intent == "khata_query":
            return khata(conn, user, parsed.customer_name)
        if intent == "stock_query":
            return stock(conn, user, parsed.items)
        if intent == "mark_delivered":
            return delivered(conn, user, parsed.customer_name)
    return [Reply(msg("HELP_SHOPKEEPER"))]


# ------------------------------------------------------------------------------------------------
# Who is the shop?
# ------------------------------------------------------------------------------------------------
def shop_user(conn, sender: str):
    from sqlalchemy import text

    from backend.app.deps import CurrentUser

    row = conn.execute(text("""SELECT u.id, u.shop_id, u.role, u.name, u.phone FROM users u
                               JOIN shops s ON s.id = u.shop_id
                               WHERE u.phone = :p AND u.is_active AND s.is_active"""),
                       {"p": "+" + sender.lstrip("+")}).mappings().first()
    if row is None:
        row = conn.execute(text("""SELECT u.id, u.shop_id, u.role, u.name, u.phone FROM users u
                                   JOIN shops s ON s.id = u.shop_id
                                   WHERE s.name = :n AND u.is_active ORDER BY u.id LIMIT 1"""),
                           {"n": DEMO_SHOP}).mappings().first()
    if row is None:
        raise RuntimeError(f"No shop user for {sender} and no demo shop {DEMO_SHOP!r}")
    return CurrentUser(row["id"], row["shop_id"], row["role"], row["name"], row["phone"])


# ------------------------------------------------------------------------------------------------
# Orders
# ------------------------------------------------------------------------------------------------
_HONORIFICS = r"\b(bhai|bhaiya|baji|sahib|sahab|saab|ji|jee|ke liye|ka|ki|ko|ke)\b"


def clean_name(s: str) -> str:
    s = re.sub(_HONORIFICS, " ", s, flags=re.I)
    s = re.sub(r"[^\w\s؀-ۿ]", " ", s)
    return " ".join(w.capitalize() for w in s.split())


COMMAND_WORDS = r"\b(khata|khaata|stock|deliver|delivered|order|bill|hisab|hisaab|baqi)\b"


def looks_like_name(s: str) -> bool:
    """A reply to 'which customer?': a few words, no numbers, not a command like 'Kamran ka khata'."""
    return 0 < len(s.split()) <= 5 and not re.search(r"\d", s) and not re.search(COMMAND_WORDS, s, re.I)


def order_with_customer(conn, user, sender: str, p: Pending) -> list[Reply]:
    from ai.matcher import find_customer, load_customers

    typed = p.parsed.customer_name
    found = find_customer(typed, load_customers(conn, user.shop_id))
    if found.customer:
        return make_bill(conn, user, p, customer_id=found.customer.id)
    if found.choices:
        p.choices = found.choices
        p.at = time.time()
        PENDING[sender] = p
        lines = [msg("CUSTOMER_PICK", name=typed, count=len(found.choices))]
        lines += [f"{n}. {c.label()}" for n, c in enumerate(found.choices, start=1)]
        lines.append("Number likhein (jaise 1), ya 'cancel'.")
        return [Reply("\n".join(lines))]
    # Nobody with this name: save a new customer (no phone yet) so the bill has a name.
    from backend.app.routers.customers import CustomerIn, create_customer

    new = create_customer(CustomerIn(name=typed), user, conn)
    out = make_bill(conn, user, p, customer_id=new["id"])
    out[0].text = f"'{typed}' naya customer save kar diya (number baad mein dashboard pe daal dein).\n\n" + out[0].text
    return out


def make_bill(conn, user, p: Pending, *, customer_id: int | None) -> list[Reply]:
    from ai.matcher import load_products, match_items
    from backend.app.routers.orders import DraftBillIn, OrderIn, create_order, draft_bill

    matched = match_items(p.parsed.items, load_products(conn, user.shop_id))
    order = create_order(OrderIn(source=p.source, order_text=p.order_text[:4000],
                                 customer_name_typed=(p.parsed.customer_name or None),
                                 customer_id=customer_id, wa_message_id=p.wa_message_id,
                                 parsed=p.parsed.model_dump(mode="json")), user, conn)
    bill = draft_bill(order["id"], DraftBillIn(customer_id=customer_id,
                                                items=[m.model_dump(mode="json") for m in matched]), user, conn)
    replies = [Reply(bill_summary(bill, p.parsed))]
    pdf = bill_pdf(conn, user.shop_id, bill["id"])
    if pdf:
        replies.append(Reply(pdf=pdf, filename=f"invoice_ref_{bill['id']}.pdf"))
    return replies


def bill_summary(bill: dict, parsed) -> str:
    who = bill["customer"]["name"] if bill.get("customer") else "Walk-in"
    out = [f"Bill tayyar (draft #{bill['id']}): {who}"]
    flagged = 0
    for line in bill["lines"]:
        qty = line["quantity"]
        if line["product_id"] is None:
            flagged += 1
            out.append(f"{line['line_no']}. ⚠️ '{line['description']}' samajh nahi aaya, dashboard pe item chunein")
        else:
            mark = " ⚠️ check karein" if line["needs_review"] else ""
            if line["needs_review"]:
                flagged += 1
            out.append(f"{line['line_no']}. {line['description']} x {qty} = Rs {rs(float(line['line_total']))}{mark}")
    if float(bill.get("discount_total") or 0):
        out.append(f"Discount: Rs {rs(float(bill['discount_total']))}")
    out.append(f"Total: Rs {rs(float(bill['total']))}")
    if parsed.payment is not None:
        out.append("Payment: " + ("Udhaar (khata)" if parsed.payment.value == "credit" else "Cash"))
    if parsed.note:
        out.append(f"Note: {parsed.note}")
    if flagged:
        out.append(f"\n{flagged} item(s) check karne hain. Dashboard pe theek kar ke bill bhejein.")
    return "\n".join(out)


def bill_pdf(conn, shop_id: int, bill_id: int) -> bytes | None:
    try:
        from fastapi.encoders import jsonable_encoder

        from backend.app.routers.shop import shop_dict
        from backend.app.services import billing
        from pdf.invoice import make_invoice_pdf

        bill = billing.bill_json(conn, shop_id, bill_id)
        return make_invoice_pdf(bill, jsonable_encoder(shop_dict(conn, shop_id)))
    except Exception as e:                       # the text reply still goes out without the PDF
        print("invoice PDF failed:", repr(e))
        return None


# ------------------------------------------------------------------------------------------------
# Khata, stock, delivered
# ------------------------------------------------------------------------------------------------
def _one_customer(conn, user, typed: str | None):
    from ai.matcher import find_customer, load_customers

    if not typed:
        return None, [Reply("Customer ka naam bhi likhein, jaise: 'Kamran Raza ka khata'.")]
    found = find_customer(typed, load_customers(conn, user.shop_id))
    if found.customer:
        return found.customer, None
    if found.choices:
        names = "\n".join(f"- {c.label()}" for c in found.choices)
        return None, [Reply(f"'{typed}' naam ke kai customer hain:\n{names}\nPoora naam likhein.")]
    return None, [Reply(f"'{typed}' naam ka koi customer save nahi.")]


def khata(conn, user, typed: str | None) -> list[Reply]:
    from sqlalchemy import text

    c, err = _one_customer(conn, user, typed)
    if err:
        return err
    bal = conn.execute(text("SELECT balance FROM customer_balances WHERE shop_id = :s AND customer_id = :c"),
                       {"s": user.shop_id, "c": c.id}).scalar() or 0
    bal = float(bal)
    if bal > 0:
        return [Reply(f"{c.label()} ka baqi: Rs {rs(bal)}")]
    if bal < 0:
        return [Reply(f"{c.label()} ka advance: Rs {rs(-bal)} (dukaan ne dena hai)")]
    return [Reply(f"{c.label()} ka khata saaf hai: Rs 0")]


def stock(conn, user, items) -> list[Reply]:
    from ai.matcher import best_product, load_products

    if not items:
        return [Reply("Kis item ka stock? Jaise: 'Samsung 25W charger ka stock'.")]
    p = best_product(items[0], load_products(conn, user.shop_id))
    if p is None:
        return [Reply(f"'{items[0].text}' ka product nahi mila.")]
    if p.stock_qty is None:
        return [Reply(f"{p.display_name}: stock count save nahi.")]
    return [Reply(f"{p.display_name}: {p.stock_qty} {p.unit} stock mein. Qeemat Rs {rs(p.retail_price)}")]


def delivered(conn, user, typed: str | None) -> list[Reply]:
    from sqlalchemy import text

    from backend.app.routers.payments import deliver_bill

    c, err = _one_customer(conn, user, typed)
    if err:
        return err
    bill_id = conn.execute(text("""SELECT id FROM bills WHERE shop_id = :s AND customer_id = :c
                                   AND status = 'confirmed' AND delivered_at IS NULL
                                   ORDER BY confirmed_at DESC LIMIT 1"""), {"s": user.shop_id, "c": c.id}).scalar()
    if bill_id is None:
        return [Reply(f"{c.label()} ka koi confirmed bill deliver hone ke liye baqi nahi.")]
    deliver_bill(bill_id, user, conn)
    return [Reply(f"{c.label()} ka bill #{bill_id} delivered mark kar diya. ✅")]
