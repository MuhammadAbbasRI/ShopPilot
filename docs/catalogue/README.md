# Electronics catalogue (demo)

**Week 1 shared file.** 200 common electronics items, for loading into the 2 demo shops and for testing the product matcher.

**All prices and stock are DEMO values.** Prices are rough market prices, rounded, and are not a quote from any shop or brand. No data comes from a real shop.

## Files
| File | What it is |
|---|---|
| `electronics_catalogue.csv` | The 200 products, in the products CSV import columns |
| `bike_parts_catalogue.csv` | 30 motorcycle spare parts for CD70 and CG125 (back light complete, head complete, chain kit ...). Category `Motorcycle Part` (migration 0004); the bike is the `variant`. Prices are from an earlier billing project's parts price list, used here for the demo only; wholesale is retail minus 10%, stock is 10. |
| `new_categories.csv` | 10 categories the catalogue needs that the database seed doesn't have yet |
| `check_catalogue.py` | Checks the CSV against the import rules. Run `py check_catalogue.py` after every edit. |

## Columns
`category, brand, model, variant, display_name, unit, colour, retail_price, tax_rate_pct, wholesale_price, stock_qty, low_stock_threshold, track_serial, aliases`

| Column | Notes |
|---|---|
| `unit` | One of `piece, set, pair, box, dozen, metre, job`. Wire is priced **per metre**. A full coil (90m) is its own product. |
| `retail_price` | Price in rupees, tax included. |
| `wholesale_price` | Demo value: retail minus 12%. |
| `stock_qty` | **Blank means not counted yet**, which is different from 0 (out of stock). Both cases are included on purpose. |
| `aliases` | Other names customers use, separated by `\|`. Includes spelling variants ("typc"), Roman Urdu ("chhat ka pankha", "istri") and some Urdu script. |

## What's in it
| Category | Items | Category | Items |
|---|---|---|---|
| Data Cable | 26 | Battery | 15 |
| Charger | 25 | Small Appliance | 13 |
| Lighting | 24 | Power Bank | 11 |
| Audio | 21 | Electric Wire | 11 |
| Switch & Socket | 18 | Electric Fan | 10 |
| Accessory | 16 | Extension Board | 6 |
| | | UPS & Inverter | 4 |

## Included on purpose, for the product matcher
- **Same item, different spec:** Type-C, Micro USB and Lightning cables; 20W, 25W and 33W chargers; 1m and 2m cables; LED bulbs from 7W to 30W.
- **Same model, different variant:** the Samsung EP-TA200 charger (Type-C or Micro USB), the EP-TA800 charger with or without a cable, and Audionic Airbuds in Black or White.
- **Same product sold loose or by the box:** Philips 12W bulbs and 18W tube lights (`unit: box`).
- **Same alias on several products:** "car charger", "pedestal pankha", "12W bulb". The matcher has to use the brand or details to choose between them, or ask.

## Editing
1. Edit the CSV (in Google Sheets: File > Import, then download as CSV).
2. Keep the column names exactly as they are and save as UTF-8.
3. Run `py check_catalogue.py`, and fix every FAIL line before pushing.
