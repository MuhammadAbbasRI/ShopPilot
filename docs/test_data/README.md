# Test data (demo)

**Week 1 shared file.** 100 test orders and 30 test customers for testing the parser, product matcher, customer finder and the full order flow.

**Everything here is fake.** The names are made up, the phone numbers are placeholders (`+92300000xxxx`), and the products come from [the demo catalogue](../catalogue/).

## Files
| File | What it is |
|---|---|
| `test_customers.csv` | 30 customers, in the customers CSV import columns: `name, customer_type, business_name, phone, area` |
| `test_orders.json` | 100 messages, each with the correct answer |
| `check_test_data.py` | Checks the orders against the parser format, the catalogue and the customers. Run it after every edit: `py check_test_data.py` (needs `pip install -r ../../ai/requirements.txt`). |

## Mix
| | Count |
|---|---|
| Roman Urdu / Urdu / English | 50 / 25 / 25 |
| Orders | 84 (139 items) |
| Stock, khata and deliver commands | 6 / 4 / 3 |
| Not an order or command | 3 |

## One order in `test_orders.json`
```json
{
  "id": "T003",
  "language": "roman_urdu",
  "message": "3 Philips 12 watt bulb bhej do Sana baji ko, cash",
  "expected": { "intent": "order", "customer_name": "Sana", "payment": "cash", "items": [ ... ], "note": null },
  "customer_match": "ask",
  "item_matches": [ { "match": "Philips LED Bulb 12W" } ]
}
```
| Field | Meaning |
|---|---|
| `expected` | The exact parser answer, in the format of [ai/parser_schema.py](../../ai/parser_schema.py) |
| `customer_match` | The test customer the customer finder should pick. `"ask"` means two or more fit, so the bot must ask. `"new"` means none fit. `null` means no name was given. |
| `item_matches` | For each item, the catalogue `display_name` the product matcher should pick. If none should be picked, `match` is `null` and `why` is `"several fit"` (ask the shopkeeper) or `"not in catalogue"` (flag as unknown). |
| `voice` | Present on 30 orders: which member records it, and whether to record it with background noise |

## Included on purpose
- **Names with more than one match:** three Kamrans, two Sanas, two Bilals, and Tahir vs Tariq Mahmood. Some orders give only the business name ("Mirza Batteries") or the area ("bilal hall road").
- **Vague items:** "2 charger", "1 car charger", "typc cable" without a brand, Audionic earbuds without a colour.
- **Items not in the catalogue:** a TV, a geyser, a microwave, a soldering iron, phone covers.
- **Units:** darjan, dabba, jora, meter, coil.
- **Hard cases:** number words (ek, do, teen, دو), spelling mistakes ("samsng", "typc"), mixed payment, a delivery note, and a message with no customer name.

## Voice notes (6 per member)
Read each message aloud the way you would say it in the market. You don't have to read it word for word. Record **with noise** in a busy place (market, road, a shop with a fan running). Record the others somewhere quiet.

Send the voice notes on WhatsApp to the test number, then save them as `M<member>_<id>.ogg` (e.g. `M1_T001.ogg`). Keep the audio files out of the repo.

| Member | Orders (★ = with noise) |
|---|---|
| 1 | T001, T005, T008, T033★, T051★, T060 |
| 2 | T002, T009, T012★, T046, T055★, T063 |
| 3 | T003, T017, T024★, T047, T058★, T076 |
| 4 | T006, T018, T026★, T049, T066★, T081 |
| 5 | T010, T021, T034★, T045, T068★, T086 |

Each member reads at least one Urdu-script order. Read it in spoken Urdu.
