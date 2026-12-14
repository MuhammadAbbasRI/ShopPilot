"""WBS task: Customers. From the dashboard, from a CSV, or from shared WhatsApp contact cards,
with a record of who agreed to get bills on WhatsApp."""
API = "/api/v1"


def test_customer_list_has_balance_and_consent(client, abc):
    d = client.get(f"{API}/customers", headers=abc).json()
    assert d["total"] >= 3
    c = d["items"][0]
    assert set(c) == {"id", "name", "customer_type", "business_name", "phone", "area", "discount_pct", "credit_limit",
                      "notes", "is_active", "balance", "consent_status"}
    assert isinstance(c["balance"], float) and c["consent_status"] == "opted_in"
    # The balance is the khata balance (0 until a bill is confirmed; Week 3 tests may have added bills).
    assert c["balance"] == client.get(f"{API}/customers/{c['id']}/khata", headers=abc).json()["balance"]


def test_add_customer_with_consent_and_phone_written_any_way(client, abc):
    r = client.post(f"{API}/customers", headers=abc, json={"name": "Kamran Ali (DEMO)", "phone": "0300 0000104",
                                                           "area": "Gulberg",
                                                           "consent": {"status": "opted_in", "method": "dashboard"}})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["phone"] == "+923000000104" and d["consent_status"] == "opted_in" and d["consent"]["method"] == "dashboard"
    assert d["default_discount_pct"] == 4.0 and d["balance"] == 0.0


def test_consent_is_optional(client, abc):
    d = client.post(f"{API}/customers", headers=abc, json={"name": "Walk-in Buyer (DEMO)"}).json()
    assert d["consent_status"] == "not_recorded" and d["consent"] is None and d["phone"] is None


def test_consent_needs_a_phone(client, abc):
    r = client.post(f"{API}/customers", headers=abc, json={"name": "No Phone (DEMO)",
                                                           "consent": {"status": "opted_in", "method": "in_person"}})
    assert r.status_code == 422 and r.json()["error"]["details"]["fields"][0]["field"] == "consent"


def test_same_phone_twice_in_one_shop_is_refused_but_fine_in_another_shop(client, abc, xyz):
    r = client.post(f"{API}/customers", headers=abc, json={"name": "Copy (DEMO)", "phone": "+923000000101"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "customer_exists"
    r = client.post(f"{API}/customers", headers=xyz, json={"name": "Bilal at XYZ (DEMO)", "phone": "+923000000101"})
    assert r.status_code == 201


def test_bad_phone_gives_a_field_error(client, abc):
    r = client.post(f"{API}/customers", headers=abc, json={"name": "X (DEMO)", "phone": "12"})
    f = r.json()["error"]["details"]["fields"][0]
    assert r.status_code == 422 and f["field"] == "phone" and "+923001234567" in f["message"]


def test_shop_customer_gets_the_shop_discount(client, abc):
    d = client.get(f"{API}/customers/2", headers=abc).json()
    assert d["customer_type"] == "shop" and d["default_discount_pct"] == 6.0


def test_edit_customer_and_personal_discount(client, abc):
    d = client.patch(f"{API}/customers/2", headers=abc, json={"discount_pct": 8, "notes": "Pays every Saturday (DEMO)"}).json()
    assert d["discount_pct"] == 8.0 and d["default_discount_pct"] == 8.0
    client.patch(f"{API}/customers/2", headers=abc, json={"discount_pct": None})


def test_one_shop_cannot_see_another_shops_customers(client, abc, xyz):
    assert client.get(f"{API}/customers/1", headers=xyz).status_code == 404
    names = [c["name"] for c in client.get(f"{API}/customers", headers=xyz).json()["items"]]
    assert "Usman Raza (DEMO)" not in names


def test_customer_replies_stop(client, abc):
    r = client.post(f"{API}/customers/1/consents", headers=abc,
                    json={"status": "opted_out", "method": "whatsapp_reply", "note": "Replied STOP"})
    assert r.status_code == 201 and r.json()["status"] == "opted_out" and r.json()["phone"] == "+923000000101"
    assert client.get(f"{API}/customers/1", headers=abc).json()["consent_status"] == "opted_out"
    client.post(f"{API}/customers/1/consents", headers=abc, json={"status": "opted_in", "method": "whatsapp_reply"})


def test_search_and_filters(client, abc):
    d = client.get(f"{API}/customers", params={"search": "raza"}, headers=abc).json()
    assert [c["name"] for c in d["items"]] == ["Usman Raza (DEMO)"]
    assert {c["customer_type"] for c in client.get(f"{API}/customers?customer_type=shop", headers=abc).json()["items"]} == {"shop"}


def test_customers_csv_upload(client, abc):
    csv_text = ("name,customer_type,business_name,phone,area,whatsapp_consent\n"
                "Hamza Shah (DEMO),shop,Shah Electric (DEMO),0300-0000201,Anarkali,yes\n"
                "Ayesha Noor (DEMO),regular,,+923000000202,Model Town,\n"
                "Copy of Bilal (DEMO),regular,,+923000000101,,yes\n")
    r = client.post(f"{API}/customers/import", headers=abc,
                    files={"file": ("customers.csv", csv_text.encode(), "text/csv")}).json()
    assert r["rows_total"] == 3 and r["rows_ok"] == 2
    assert r["errors"] == [{"row": 4, "column": "phone", "message": "This phone number is already a customer"}]
    hamza = client.get(f"{API}/customers", params={"search": "Hamza"}, headers=abc).json()["items"][0]
    assert hamza["phone"] == "+923000000201" and hamza["consent_status"] == "opted_in"
    ayesha = client.get(f"{API}/customers", params={"search": "Ayesha"}, headers=abc).json()["items"][0]
    assert ayesha["consent_status"] == "not_recorded"


def test_contact_cards_shared_on_whatsapp(client, abc):
    vcf = ("BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Zain Malik (DEMO)\r\nTEL;type=CELL:+92 300 0000301\r\nEND:VCARD\r\n"
           "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Raza;Fatima (DEMO);;;\r\nTEL:0300-0000302\r\nEND:VCARD\r\n")
    dry = client.post(f"{API}/customers/import?dry_run=true&consent=true", headers=abc,
                      files={"file": ("contacts.vcf", vcf.encode(), "text/vcard")}).json()
    assert dry["rows_ok"] == 2 and client.get(f"{API}/customers", params={"search": "Zain"}, headers=abc).json()["total"] == 0
    r = client.post(f"{API}/customers/import?consent=true", headers=abc,
                    files={"file": ("contacts.vcf", vcf.encode(), "text/vcard")}).json()
    assert r["rows_ok"] == 2
    zain = client.get(f"{API}/customers", params={"search": "Zain"}, headers=abc).json()["items"][0]
    assert zain["phone"] == "+923000000301" and zain["consent_status"] == "opted_in"
    fatima = client.get(f"{API}/customers", params={"search": "Fatima"}, headers=abc).json()["items"][0]
    assert fatima["name"] == "Fatima (DEMO) Raza"
    got = client.get(f"{API}/customers/{zain['id']}", headers=abc).json()
    assert got["consent"]["method"] == "contact_card"
