"""
Checks ai/parser_examples.json against ai/parser_schema.py and the rules in PARSER_RULES.md.
Run from the ai folder:   py check_parser_examples.py
Prints OK, or one FAIL line per problem.
"""

import json
import re
from pathlib import Path

from pydantic import ValidationError

from parser_schema import SCHEMA_VERSION, Intent, ParsedMessage

HERE = Path(__file__).parent
data = json.loads((HERE / "parser_examples.json").read_text(encoding="utf-8"))
problems = []


def check(ok, text):
    if not ok:
        problems.append(text)


check(data.get("schema_version") == SCHEMA_VERSION,
      f"schema_version is {data.get('schema_version')}, parser_schema.py says {SCHEMA_VERSION}")

examples = data["examples"]
check(len(examples) >= 10, f"need at least 10 examples, found {len(examples)}")
ids = [e["id"] for e in examples]
check(len(ids) == len(set(ids)), "example ids must be unique")

seen_intents, seen_languages = set(), set()
# Words that must already be normalised in details (rule: '25 watt' -> '25W', 'typc' -> 'Type-C').
NOT_NORMALISED = re.compile(r"watt|typc|type c|c type|meter|metre", re.IGNORECASE)

for e in examples:
    eid = e["id"]
    check(e.get("message", "").strip() != "", f"{eid}: message is empty")
    check(e.get("language") in {"roman_urdu", "urdu", "english"}, f"{eid}: language must be roman_urdu, urdu or english")
    seen_languages.add(e.get("language"))
    try:
        p = ParsedMessage.model_validate(e["expected"])
    except ValidationError as err:
        problems.append(f"{eid}: does not fit the schema:\n{err}")
        continue
    seen_intents.add(p.intent)

    if p.intent == Intent.ORDER:
        check(len(p.items) >= 1, f"{eid}: an order needs at least one item")
    elif p.intent == Intent.STOCK_QUERY:
        check(len(p.items) == 1, f"{eid}: a stock query needs exactly one item")
        check(p.customer_name is None, f"{eid}: a stock query has no customer")
    else:
        check(p.items == [], f"{eid}: {p.intent.value} must have no items")
    if p.intent in (Intent.KHATA_QUERY, Intent.MARK_DELIVERED):
        check(p.customer_name is not None, f"{eid}: {p.intent.value} needs a customer name")
    if p.intent == Intent.UNKNOWN:
        check(p.customer_name is None and p.payment is None, f"{eid}: unknown must be empty")

    if p.customer_name is not None:
        check(p.customer_name.isascii(), f"{eid}: customer_name must be in English letters")
        check(p.customer_name == p.customer_name.strip(), f"{eid}: customer_name has extra spaces")
        check(all(w[0].isupper() for w in p.customer_name.split()),
              f"{eid}: customer_name words must start with a capital")
        check(not re.search(r"\b(bhai|baji|sahib|ke liye)\b", p.customer_name, re.IGNORECASE),
              f"{eid}: remove bhai/baji/sahib/ke liye from customer_name")

    for item in p.items:
        check(item.text in e["message"], f"{eid}: item text '{item.text}' is not in the message word for word")
        check(item.item == item.item.lower() and item.item.isascii(),
              f"{eid}: item '{item.item}' must be lowercase English")
        for d in item.details:
            check(not NOT_NORMALISED.search(d), f"{eid}: detail '{d}' is not normalised (see PARSER_RULES.md)")

check(seen_languages == {"roman_urdu", "urdu", "english"}, f"examples must cover all 3 languages, found {seen_languages}")
check(seen_intents == set(Intent), f"examples must cover every intent, missing {set(Intent) - seen_intents}")

if problems:
    for p in problems:
        print("FAIL", p)
    raise SystemExit(1)
print(f"OK  {len(examples)} examples fit the schema and the rules")
