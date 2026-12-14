"""WBS tasks: Products (add, edit, CSV upload, catalogue in 2 demo shops) and Inventory list."""
API = "/api/v1"
AC_ID = 2          # Alpha AC-18INV in ABC Traders


def _csv(text):
    return {"file": ("catalogue.csv", text.encode("utf-8"), "text/csv")}


def test_catalogue_is_loaded_in_both_demo_shops(client, abc, xyz):
    a = client.get(f"{API}/products?page_size=100", headers=abc).json()
    b = client.get(f"{API}/products?page_size=100", headers=xyz).json()
    assert a["total"] >= 15 and b["total"] >= 15
    assert {i["model"] for i in a["items"]} >= {"AC-18INV", "WM-100", "TV-43Q", "RF-300", "BL-500"}
    assert {i["model"] for i in b["items"]} >= {"AC-18INV", "WM-100", "TV-43Q", "RF-300", "BL-500"}
    assert not ({i["id"] for i in a["items"]} & {i["id"] for i in b["items"]})      # different rows


def test_list_item_has_the_fields_of_the_api_list_and_money_is_a_number(client, abc):
    item = client.get(f"{API}/products", headers=abc).json()["items"][0]
    assert set(item) == {"id", "display_name", "model", "variant", "retail_price", "stock_qty", "stock_status",
                         "low_stock_threshold", "unit", "category", "brand"}
    assert isinstance(item["retail_price"], float)


def test_search_finds_the_names_customers_use(client, abc):
    d = client.get(f"{API}/products", params={"search": "dedh ton"}, headers=abc).json()
    assert [i["model"] for i in d["items"]] == ["AC-18INV"]
    d = client.get(f"{API}/products", params={"search": "geyser"}, headers=abc).json()
    assert d["items"][0]["model"] == "WH-35"


def test_stock_status_filter_takes_a_list_and_low_does_not_include_out(client, abc):
    low = client.get(f"{API}/products?stock_status=low", headers=abc).json()["items"]
    both = client.get(f"{API}/products?stock_status=low,out", headers=abc).json()["items"]
    assert {i["stock_status"] for i in low} == {"low"}
    assert {i["stock_status"] for i in both} == {"low", "out"}
    r = client.get(f"{API}/products?stock_status=finished", headers=abc)
    assert r.status_code == 422 and r.json()["error"]["details"]["fields"][0]["field"] == "stock_status"


def test_not_counted_is_never_shown_as_zero(client, abc):
    tv = client.get(f"{API}/products?search=TV-43Q", headers=abc).json()["items"][0]
    assert tv["stock_qty"] is None and tv["stock_status"] == "unknown"
    out = client.get(f"{API}/products?search=CL-60", headers=abc).json()["items"][0]
    assert out["stock_qty"] == 0 and out["stock_status"] == "out"


def test_product_detail_with_warranty_and_aliases(client, abc):
    d = client.get(f"{API}/products/{AC_ID}", headers=abc).json()
    assert d["model"] == "AC-18INV" and d["warranty_text"] == "Compressor 10 years"
    assert d["aliases"] == ["dedh ton alpha", "1.5 ton inverter"] and d["tax_on_retail_price"] is True
    assert "cost_price" not in d                               # private, never sent


def test_one_shop_cannot_see_or_change_another_shops_product(client, abc, xyz):
    assert client.get(f"{API}/products/{AC_ID}", headers=xyz).status_code == 404
    assert client.patch(f"{API}/products/{AC_ID}", headers=xyz, json={"retail_price": 1}).status_code == 404
    assert client.get(f"{API}/products/{AC_ID}/stock-movements", headers=xyz).status_code == 404


def test_add_product_picks_the_warranty_and_unit_by_itself(client, abc):
    body = {"category_id": 1, "brand_id": 1, "model": "AC-12INV", "display_name": "Alpha AC-12INV Inverter AC 1 Ton",
            "specs": {"capacity_ton": 1, "type": "split", "inverter": True}, "retail_price": 120000,
            "low_stock_threshold": 1, "aliases": ["ek ton alpha"]}
    r = client.post(f"{API}/products", headers=abc, json=body)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["unit"] == "set" and d["warranty_text"] == "Compressor 10 years" and d["stock_status"] == "unknown"
    again = client.post(f"{API}/products", headers=abc, json={**body, "model": "ac-12inv"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "product_exists"


def test_wrong_spec_values_are_refused_by_the_database(client, abc):
    body = {"category_id": 1, "brand_id": 1, "model": "AC-24INV", "display_name": "Alpha AC-24INV",
            "specs": {"capacity_ton": "dedh"}, "retail_price": 170000}
    r = client.post(f"{API}/products", headers=abc, json=body)
    assert r.status_code == 422 and "capacity_ton" in r.json()["error"]["details"]["fields"][0]["message"]


def test_edit_price_keeps_the_old_price_in_history(client, abc):
    r = client.patch(f"{API}/products/{AC_ID}", headers=abc, json={"retail_price": 155000, "price_list_date": "2026-12-01"})
    assert r.status_code == 200 and r.json()["retail_price"] == 155000.0
    from sqlalchemy import text
    from app.db import engine
    with engine.connect() as c:
        old = c.execute(text("SELECT retail_price FROM product_price_history WHERE product_id = :p"), {"p": AC_ID}).scalar()
    assert float(old) == 150000.0
    client.patch(f"{API}/products/{AC_ID}", headers=abc, json={"retail_price": 150000})


def test_stock_cannot_be_typed_over(client, abc):
    r = client.patch(f"{API}/products/{AC_ID}", headers=abc, json={"stock_qty": 50})
    assert r.status_code == 422
    assert r.json()["error"]["details"]["fields"][0]["field"] == "stock_qty"


def test_opening_count_then_damage_with_history(client, abc):
    tv = client.get(f"{API}/products?search=TV-43Q", headers=abc).json()["items"][0]
    r = client.post(f"{API}/products/{tv['id']}/stock-movements", headers=abc,
                    json={"movement_type": "opening", "quantity_change": 5, "reason": "First physical count"})
    assert r.status_code == 201 and r.json()["product"]["stock_qty"] == 5 and r.json()["product"]["stock_status"] == "ok"
    again = client.post(f"{API}/products/{tv['id']}/stock-movements", headers=abc,
                        json={"movement_type": "opening", "quantity_change": 7})
    assert again.status_code == 409                                   # counted already: use an adjustment
    wrong = client.post(f"{API}/products/{tv['id']}/stock-movements", headers=abc,
                        json={"movement_type": "damaged", "quantity_change": 1})
    assert wrong.status_code == 422                                   # damage must be a minus number
    ok = client.post(f"{API}/products/{tv['id']}/stock-movements", headers=abc,
                     json={"movement_type": "damaged", "quantity_change": -1, "reason": "Broken screen"})
    assert ok.json()["product"]["stock_qty"] == 4
    hist = client.get(f"{API}/products/{tv['id']}/stock-movements", headers=abc).json()["items"]
    assert [(h["movement_type"], h["stock_after"]) for h in hist] == [("opening", 5), ("damaged", 4)]


def test_sales_cannot_be_typed_as_stock_movements(client, abc):
    r = client.post(f"{API}/products/{AC_ID}/stock-movements", headers=abc, json={"movement_type": "sale", "quantity_change": -1})
    assert r.status_code == 422


def test_low_stock_alert_lists_low_out_and_not_counted(client, abc):
    d = client.get(f"{API}/alerts/low-stock", headers=abc).json()
    statuses = [i["stock_status"] for i in d["items"]]
    assert statuses == sorted(statuses, key=["low", "out", "unknown"].index)       # low first, then out, then unknown
    assert d["counts"]["out"] >= 1 and d["counts"]["low"] >= 1 and sum(d["counts"].values()) == len(d["items"])


def test_csv_with_wrong_headers_is_refused_before_reading_rows(client, abc):
    r = client.post(f"{API}/products/import", headers=abc,
                    files=_csv("category,model,display_name,Retail price incl. tax (Rs)\nLED TV,X,Y,1\n"))
    assert r.status_code == 422
    e = r.json()["error"]
    assert e["code"] == "invalid_csv" and e["details"]["missing_columns"] == ["retail_price"]
    assert e["details"]["unknown_columns"] == ["Retail price incl. tax (Rs)"]


CSV = ("category,brand,model,display_name,retail_price,stock_qty,aliases\n"
       "LED TV,Gamma,TV-55U,Gamma TV-55U 55 inch 4K TV,130000,2,55 inch led\n"           # row 2: fine
       "LED TV,Gamma,TV-65U,Gamma TV-65U 65 inch,0,,\n"                                  # row 3: price 0
       "LED TV,Gamma,TV-75U ,Gamma TV-75U,250000,,\n"                                    # row 4: space after model
       "Air Conditioner,Alpha,AC-18INV,Alpha AC-18INV Inverter AC 1.5 Ton,150000,9,\n"   # row 5: already counted
       "Spaceship,Alpha,X1,X1,1000,,\n")                                                 # row 6: unknown category


def test_csv_dry_run_checks_but_saves_nothing(client, abc):
    r = client.post(f"{API}/products/import?dry_run=true", headers=abc, files=_csv(CSV)).json()
    assert r["dry_run"] is True and r["rows_total"] == 5 and r["rows_ok"] == 1 and r["rows_with_errors"] == 4
    assert [(e["row"], e["column"]) for e in r["errors"]] == [(3, "retail_price"), (4, "model"), (5, "stock_qty"), (6, "category")]
    assert r["errors"][1]["message"] == "Model has a space at the end"
    assert r["errors"][2]["message"] == "Stock already counted for this product; use a stock movement"
    assert client.get(f"{API}/products?search=TV-55U", headers=abc).json()["total"] == 0


def test_csv_upload_saves_good_rows_with_opening_stock(client, abc):
    r = client.post(f"{API}/products/import", headers=abc, files=_csv(CSV)).json()
    assert r["dry_run"] is False and r["rows_ok"] == 1
    tv = client.get(f"{API}/products?search=TV-55U", headers=abc).json()["items"][0]
    assert tv["stock_qty"] == 2 and tv["retail_price"] == 130000.0
    hist = client.get(f"{API}/products/{tv['id']}/stock-movements", headers=abc).json()["items"]
    assert hist[0]["movement_type"] == "opening"


def test_csv_from_excel_with_bom_and_commas_in_prices(client, abc):
    text = "﻿category,model,display_name,retail_price\nSmall Appliance,IR-10,Steam Iron IR-10,\"4,500\"\n"
    r = client.post(f"{API}/products/import", headers=abc, files=_csv(text)).json()
    assert r["rows_ok"] == 1, r
    assert client.get(f"{API}/products?search=IR-10", headers=abc).json()["items"][0]["retail_price"] == 4500.0


def test_categories_have_spec_types_and_brands_list(client, abc):
    cats = client.get(f"{API}/categories", headers=abc).json()["items"]
    ac = next(c for c in cats if c["name"] == "Air Conditioner")
    assert ac["spec_types"]["capacity_ton"] == {"type": "number", "unit": "ton"}
    assert [b["name"] for b in client.get(f"{API}/brands", headers=abc).json()["items"]][:5] == ["Alpha", "Beta", "Gamma", "Delta", "Sigma"]


def test_abbas_small_electronics_categories_exist(client, abc):
    """Migration 0003: the 10 categories from Abbas's catalogue, so his 200 items can be uploaded."""
    cats = {c["name"]: c for c in client.get(f"{API}/categories", headers=abc).json()["items"]}
    for name in ("Charger", "Data Cable", "Audio", "Power Bank", "Lighting", "Switch & Socket",
                 "Extension Board", "Electric Wire", "Battery", "UPS & Inverter"):
        assert name in cats, name
    assert cats["Electric Wire"]["default_unit"] == "metre"
    assert cats["UPS & Inverter"]["track_serial_default"] is True
    assert cats["Charger"]["spec_types"]["watts"] == {"type": "number", "unit": "W"}


def test_small_electronics_csv_row_uploads(client, abc):
    text = ("category,brand,model,variant,display_name,unit,colour,retail_price,tax_rate_pct,"
            "wholesale_price,stock_qty,low_stock_threshold,track_serial,aliases\n"
            "Electric Wire,Omega,W-729,,Omega 7/29 wire (DEMO),metre,,95,18,,,,false,taar|wire\n")
    r = client.post(f"{API}/products/import", headers=abc, files=_csv(text)).json()
    assert r["rows_ok"] == 1, r
    item = client.get(f"{API}/products?search=W-729", headers=abc).json()["items"][0]
    assert item["unit"] == "metre" and item["category"] == "Electric Wire"
