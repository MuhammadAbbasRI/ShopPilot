"""
ai/parser.py - reads one WhatsApp message (text, or a voice-note transcript) and writes down
what it says, as a ParsedMessage (see parser_schema.py and PARSER_RULES.md).

    from ai.parser import parse_message
    parsed = parse_message("Kamran bhai 2 darjan Samsung 25W charger, udhaar")

The parser never looks up products, prices or customers; the matcher does that next.
"""
import json
from functools import lru_cache
from pathlib import Path

from pydantic import ValidationError

from ai.groq_client import GroqError, chat_json
from ai.parser_schema import ParsedMessage

HERE = Path(__file__).resolve().parent

RULES = """You read ONE WhatsApp message sent to a Pakistani electronics or motorcycle spare-parts shop and
write down what it says as JSON. The message is in Roman Urdu, Urdu script or English (often mixed). Never invent anything.

Answer with ONE JSON object with exactly these keys:
{"intent": ..., "customer_name": ..., "payment": ..., "items": [...], "note": ...}

intent: "order" (customer order), "khata_query" ("Kamran ka khata", balance asked),
  "stock_query" ("Type-C cable ka stock"), "mark_delivered" ("Kamran ka order deliver"),
  "unknown" (greeting, question, anything else).
customer_name: the name as typed WITHOUT bhai, baji, sahib, ke liye, ko, ka. Keep a place that tells
  people apart ("bilal hall road" -> "Bilal Hall Road"). Always English letters, first letters capital
  ("عمران" -> "Imran"). null if there is no name.
payment: "credit" (udhaar, khate mein, baad mein) or "cash" (cash, naqd). null if not said or mixed
  (mixed payments go in note).
items: for order every item asked for; for stock_query the one item asked about (quantity 1);
  otherwise []. Each item has exactly these keys:
  text: the exact words of this item from the message, quantity included.
  item: the kind of thing in short lowercase English: charger, data cable, led bulb, handsfree, fan,
    washing machine, ac, led tv, iron, power bank. "adapter" -> "charger", "pankha" -> "fan".
    If the kind is not said use the main word as written ("automatic").
  brand: as written, obvious spelling fixed ("samsng" -> "Samsung"). null if not said.
  model: model code as written ("A15", "WM-140A", "140"). null if not said.
  details: other words that pick the exact product, normalised: "25 watt" -> "25W",
    "typc"/"C type" -> "Type-C", "1 meter" -> "1m", colours, sizes. [] if none.
  quantity: whole number >= 1. Number words become numbers: ek 1, do 2, teen 3, char 4, paanch 5,
    chay/chhe 6, saat 7, aath 8, nau 9, das 10, ایک 1, دو 2, تین 3. 1 if no number.
  unit: only if said: darjan/درجن -> "dozen", dabba -> "box", jora -> "pair", meter/gaz -> "metre",
    set -> "set". null otherwise.
note: anything useful left over, short ("kal subah bhej dena"). null if nothing.

Motorcycle spare parts: the part stays whole in item, in lowercase English: "back light complete",
  "head complete", "chain kit", "clutch plate", "clutch boss", "clutch cable", "brake cable",
  "brake shoe", "air filter", "kick", "indicator", "head light", "mirror", "horn", "piston kit",
  "carburetor", "gear lever", "shock". Urdu words become these: بیک لائٹ کمپلیٹ -> back light complete,
  ہیڈ کمپلیٹ -> head complete, چین کٹ -> chain kit, کلچ پلیٹ -> clutch plate, کلچ کٹورہ -> clutch boss.
  The bike goes in model, written as CD70 or CG125: "70", "CD 70", "Honda 70" -> "CD70";
  "125", "CG 125", "Honda 125" -> "CG125". brand is null unless a parts brand is said.
  Example: "Imran ko 2 back light complete 70 aur ek chain kit CG125" ->
  {"intent": "order", "customer_name": "Imran", "payment": null, "note": null, "items": [
   {"text": "2 back light complete 70", "item": "back light complete", "brand": null, "model": "CD70",
    "details": [], "quantity": 2, "unit": null},
   {"text": "ek chain kit CG125", "item": "chain kit", "brand": null, "model": "CG125",
    "details": [], "quantity": 1, "unit": null}]}
"""


@lru_cache(maxsize=1)
def _examples_text() -> str:
    data = json.loads((HERE / "parser_examples.json").read_text(encoding="utf-8"))
    parts = []
    for ex in data["examples"]:
        parts.append(f"Message: {ex['message']}\nAnswer: {json.dumps(ex['expected'], ensure_ascii=False)}")
    return "\n\n".join(parts)


@lru_cache(maxsize=1)
def system_prompt() -> str:
    return RULES + "\nExamples:\n\n" + _examples_text()


class ParserError(RuntimeError):
    pass


def parse_message(message: str) -> ParsedMessage:
    """One message -> ParsedMessage. Tries twice; raises ParserError if Groq fails or the answer is bad."""
    message = (message or "").strip()
    if not message:
        return ParsedMessage(intent="unknown")
    user = f"Message: {message}\nAnswer:"
    last_error = ""
    for _ in range(2):
        try:
            raw = chat_json(system_prompt(), user if not last_error else
                            f"{user}\n(Your last answer was wrong: {last_error[:300]}. Follow the keys exactly.)")
            return clean(ParsedMessage.model_validate(raw))
        except ValidationError as e:
            last_error = str(e)
        except GroqError as e:
            last_error = str(e)
    raise ParserError(last_error)


def clean(parsed: ParsedMessage) -> ParsedMessage:
    """Small fixes the model sometimes misses: empty strings become null, items only where they belong."""
    if parsed.customer_name is not None and not parsed.customer_name.strip():
        parsed.customer_name = None
    if parsed.intent.value in ("khata_query", "mark_delivered", "unknown"):
        parsed.items = []
    for it in parsed.items:
        if it.brand is not None and not it.brand.strip():
            it.brand = None
        if it.model is not None and not it.model.strip():
            it.model = None
    return parsed
