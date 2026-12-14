# Parser rules

**WBS task:** Parser rules, Week 1 (shared file).  
**Waiting on this:** Draft bill (backend), Parser (ai).
**Files:**

- [parser_schema.py](parser_schema.py): the exact answer, as a Pydantic model
- [parser_examples.json](parser_examples.json): 11 messages, each with its correct answer
- [check_parser_examples.py](check_parser_examples.py): checks that the examples follow the schema

## What the parser does

It reads one message (text, or the transcript of a voice note) and writes down what it says. It does **not**:

- look up products, prices, stock or customers, or
- do any maths except turning number words into numbers.

## The answer

```json
{
  "intent": "order",
  "customer_name": "Kamran",
  "payment": "credit",
  "items": [
    {"text": "2 darjan Samsung 25W charger", "item": "charger", "brand": "Samsung",
     "model": null, "details": ["25W"], "quantity": 2, "unit": "dozen"}
  ],
  "note": null
}
```

| Field              | Rule                                                                                                                                                                                                                  |
| ------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `intent`           | `order`, `khata_query`, `stock_query` ("Type-C cable ka stock"), `mark_delivered` or `unknown` for anything else.                                                                                                     |
| `customer_name`    | The name as typed, without bhai, baji, sahib or ke liye. A place that tells people apart stays in the name ("Bilal Hall Road"). Always in English letters with capital first letters. `null` if there is no name.     |
| `payment`          | `credit` (udhaar, khate mein) or `cash` (cash, naqd). `null` if not said, **or if it is mixed** ("aadha cash"). Mixed payments go in `note`.                                                                          |
| `items[].text`     | The exact words of that item from the message, including the quantity.                                                                                                                                                |
| `items[].item`     | The kind of thing, in short lowercase English: charger, data cable, led bulb, handsfree, fan. "adapter" becomes charger and "pankha" becomes fan. If the kind isn't said, use the main word as written ("automatic"). |
| `items[].brand`    | As written, with obvious spelling mistakes fixed. `null` if not said.                                                                                                                                                 |
| `items[].model`    | The model code as written ("140", "WM-140A"). `null` if not said.                                                                                                                                                     |
| `items[].details`  | Other words that pick out the exact product, in standard form: `25W`, `Type-C`, `1m`, `100Ah`, colour, size.                                                                                                          |
| `items[].quantity` | A whole number of 1 or more. "ek" becomes 1 and "teen" becomes 3. **1 if there is no number.**                                                                                                                        |
| `items[].unit`     | Only if the message says it: darjan = dozen, dabba = box, jora = pair, meter = metre. `null` otherwise, so the product's own unit is used.                                                                            |
| `note`             | Anything useful left over, kept short ("kal subah bhej dena"). `null` if there is nothing.                                                                                                                            |

Item lists by intent:

- `order`: every item asked for
- `stock_query`: the one item asked about
- `khata_query`, `mark_delivered` and `unknown`: empty

## How it fills the database

| Parser answer | Database / API |
|---|---|
| whole answer | `orders.parsed` (JSON) |
| `customer_name` | `orders.customer_name_typed`. The Customer finder then sets `orders.customer_id`. |
| `items[].text` | `bill_items.description` when no product matched. Otherwise use the product's `display_name`. |
| `items[].quantity` and `unit` | `bill_items.quantity` and `bill_items.unit` (see open question 1) |
| *(Product matcher)* `product_id` | `bill_items.product_id` (`null` means an unknown item) |
| *(Product matcher)* `match_confidence` | `bill_items.match_confidence` (0 to 1) |
| *(Product matcher)* `needs_review` | `bill_items.needs_review` |

The parser never sets `product_id` or `match_confidence`. The Product matcher adds them later. Its output shape is `MatchedItem` in `parser_schema.py`.

## Open questions

1. **Unit conversion.** If the order says "2 dozen" but the product is sold by the piece, should Draft bill store `quantity 24, unit piece`? Suggestion: yes. Draft bill converts dozen to 12 pieces, and the parser keeps what was said.
2. **Missing categories.** Small electronics (charger, data cable, handsfree, LED bulb, switch, battery, wire) only fit under `Accessory` in the database seed. The categories they need are in `docs/catalogue/new_categories.csv`.
