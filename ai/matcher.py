"""
ai/matcher.py - Product matcher and Customer finder.

Product matcher: each OrderItem from the parser -> MatchedItem (product_id, match_confidence,
needs_review), by fuzzy matching against the shop's own products, brands, models and aliases.
Customer finder: the typed customer name -> one customer, several to choose from, or none.

The scoring functions are pure (lists in, answers out), so they are tested without a database.
load_products() and load_customers() read one shop's rows; every query is limited to that shop.
"""
import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from ai.parser_schema import MatchedItem, OrderItem

MATCH_BELOW = 0.55        # under this: no product (unknown item, the shopkeeper picks it)
REVIEW_BELOW = 0.80       # under this: matched but flagged for the shopkeeper
TIE_GAP = 0.03            # two different products this close: flagged


# ------------------------------------------------------------------------------------------------
# Text clean-up shared by products and customers
# ------------------------------------------------------------------------------------------------
_UNIFY = [
    (r"\b(typ\s*c|type\s*c|c\s*type|typec|usb\s*c|usb-c)\b", "type-c"),
    (r"\b(\d+)\s*(watt|watts|w)\b", r"\1w"),
    (r"\b(\d+)\s*(meter|metre|mtr|m)\b", r"\1m"),
    (r"\b(\d+)\s*(mah)\b", r"\1mah"),
    (r"\b(\d+)\s*(inch|inches|in)\b", r"\1 inch"),
    (r"\b(?:cd|honda)\s*-?\s*70\b", "cd70"),
    (r"\b(?:cg|honda)\s*-?\s*125\b", "cg125"),
    (r"\bpankha\b", "fan"),
    (r"\badapter\b", "charger"),
]


def norm(s: str | None) -> str:
    s = (s or "").lower()
    for pattern, repl in _UNIFY:
        s = re.sub(pattern, repl, s)
    s = re.sub(r"[^\w؀-ۿ-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def squash(s: str | None) -> str:
    """Model codes compared without spaces and dashes: 'WM-140A' == 'wm 140a' == 'WM140A'."""
    return re.sub(r"[^0-9a-z]", "", (s or "").lower())


# ------------------------------------------------------------------------------------------------
# Products
# ------------------------------------------------------------------------------------------------
@dataclass
class Product:
    id: int
    display_name: str
    model: str = ""
    variant: str = ""
    brand: str | None = None
    category: str = ""
    unit: str = "piece"
    retail_price: float = 0
    stock_qty: int | None = None
    aliases: list[str] = field(default_factory=list)

    def names(self) -> list[str]:
        own = [self.display_name, " ".join(x for x in (self.brand, self.model, self.variant, self.category) if x)]
        return [norm(x) for x in own + self.aliases if x]


def load_products(conn, shop_id: int) -> list[Product]:
    from sqlalchemy import text

    rows = conn.execute(text("""
        SELECT p.id, p.display_name, p.model, p.variant, b.name AS brand, c.name AS category, p.unit,
               p.retail_price, p.stock_qty,
               COALESCE((SELECT array_agg(a.alias) FROM product_aliases a WHERE a.product_id = p.id), '{}') AS aliases
        FROM products p
        JOIN categories c ON c.id = p.category_id
        LEFT JOIN brands b ON b.id = p.brand_id
        WHERE p.shop_id = :sid AND p.is_active
        ORDER BY p.id"""), {"sid": shop_id}).mappings().all()
    return [Product(id=r["id"], display_name=r["display_name"], model=r["model"] or "", variant=r["variant"] or "",
                    brand=r["brand"], category=r["category"], unit=r["unit"], retail_price=float(r["retail_price"]),
                    stock_qty=r["stock_qty"], aliases=list(r["aliases"])) for r in rows]


def score_product(item: OrderItem, p: Product) -> float:
    """0..100: how well one parsed item fits one product."""
    query = norm(" ".join(x for x in [item.brand, item.model, *item.details, item.item] if x))
    if not query:
        query = norm(item.text)
    names = p.names()
    hay = " ".join(names)
    base = max(max(fuzz.token_set_ratio(query, n) for n in names),
               max(fuzz.token_set_ratio(norm(item.text), n) for n in names) - 5)
    # Tie-break: the closer the whole wording, the better ("Samsung 25W charger" alias beats the 45W one).
    base = 0.85 * base + 0.15 * max(fuzz.token_sort_ratio(query, n) for n in names)

    # Said exactly as one of the product's names or aliases: that product, clearly.
    said = norm(re.sub(r"^\s*\d+\s*", "", item.text))
    if said in names or query in names:
        base += 5

    # The kind of thing must fit: a charger is never a data cable.
    kind = norm(item.item)
    if kind and kind not in hay:
        kind_fit = max(fuzz.partial_ratio(kind, norm(p.category)), fuzz.partial_ratio(kind, norm(p.display_name)))
        if kind_fit < 75:
            base -= 25

    if item.brand:
        if p.brand is None or max(fuzz.ratio(norm(item.brand), norm(p.brand)),
                                  fuzz.partial_ratio(norm(item.brand), norm(p.brand))) < 80:
            base -= 25
    if item.model:
        m = squash(item.model)
        if m and (m == squash(p.model) or m in squash(p.model) or any(m in squash(a) for a in p.aliases)):
            base += 15
        elif m and m not in squash(p.display_name):
            base -= 15
    for d in item.details:
        base += 4 if norm(d) and norm(d) in hay else -6
    if item.unit and item.unit.value != "piece":
        unit_word = {"box": "box", "dozen": "dozen", "pair": "pair", "set": "set", "metre": "m"}.get(item.unit.value, "")
        base += 6 if (p.unit == item.unit.value or (unit_word and unit_word in hay.split())) else -3
    return max(0.0, base)              # may pass 100: bonuses still rank the best one first


def match_item(item: OrderItem, products: list[Product]) -> MatchedItem:
    if not products:
        return MatchedItem(item=item, product_id=None, match_confidence=0, needs_review=True)
    scored = sorted(((score_product(item, p), p) for p in products), key=lambda t: t[0], reverse=True)
    best_score, best = scored[0]
    conf = round(min(best_score, 100.0) / 100, 2)
    if conf < MATCH_BELOW:
        return MatchedItem(item=item, product_id=None, match_confidence=conf, needs_review=True)
    tie = len(scored) > 1 and (best_score - scored[1][0]) / 100 < TIE_GAP
    return MatchedItem(item=item, product_id=best.id, match_confidence=conf,
                       needs_review=conf < REVIEW_BELOW or tie)


def match_items(items: list[OrderItem], products: list[Product]) -> list[MatchedItem]:
    return [match_item(it, products) for it in items]


def best_product(item: OrderItem, products: list[Product]) -> Product | None:
    m = match_item(item, products)
    return next((p for p in products if p.id == m.product_id), None)


# ------------------------------------------------------------------------------------------------
# Customers
# ------------------------------------------------------------------------------------------------
@dataclass
class Customer:
    id: int
    name: str
    area: str | None = None
    business_name: str | None = None
    customer_type: str = "regular"

    def label(self) -> str:
        extra = ", ".join(x for x in (self.business_name, self.area) if x)
        return f"{self.name} ({extra})" if extra else self.name


def load_customers(conn, shop_id: int) -> list[Customer]:
    from sqlalchemy import text

    rows = conn.execute(text("""SELECT id, name, area, business_name, customer_type FROM customers
                                WHERE shop_id = :sid AND is_active ORDER BY id"""), {"sid": shop_id}).mappings().all()
    return [Customer(**dict(r)) for r in rows]


def _strip_demo(s: str) -> str:
    return re.sub(r"\(demo\)", "", s, flags=re.I)


def score_customer(typed: str, c: Customer) -> float:
    t = norm(typed)
    full = norm(_strip_demo(" ".join(x for x in (c.name, c.area, c.business_name) if x)))
    name = norm(_strip_demo(c.name))
    if not t or not name:
        return 0.0
    whole = fuzz.token_set_ratio(t, full)
    exact_name = fuzz.ratio(t, name)
    # Every typed word should be found somewhere (name, area or shop name).
    words = t.split()
    found = sum(1 for w in words if max((fuzz.ratio(w, x) for x in full.split()), default=0) >= 85)
    coverage = found / len(words)
    return max(exact_name, whole * (0.6 + 0.4 * coverage))


@dataclass
class CustomerResult:
    customer: Customer | None            # the one customer, if sure
    choices: list[Customer]              # several close ones: ask the shopkeeper


def find_customer(typed: str | None, customers: list[Customer]) -> CustomerResult:
    if not typed or not customers:
        return CustomerResult(None, [])
    scored = sorted(((score_customer(typed, c), c) for c in customers), key=lambda t: t[0], reverse=True)
    best_score, best = scored[0]
    if best_score < 70:
        return CustomerResult(None, [])
    close = [c for s, c in scored if s >= best_score - 5 and s >= 70]
    if best_score >= 85 and len(close) == 1:
        return CustomerResult(best, [])
    return CustomerResult(None, close[:5])
