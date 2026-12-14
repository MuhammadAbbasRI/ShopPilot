"""WBS task: Backend setup and login. Owner login keeps each shop's data separate."""
API = "/api/v1"


def test_health(client):
    r = client.get(f"{API}/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "database": "ok", "version": "0.4.0"}


def test_login_gives_token_user_and_shop(client):
    r = client.post(f"{API}/auth/login", json={"phone": "+923000000001", "password": "demo-password"})
    assert r.status_code == 200
    d = r.json()
    assert d["token_type"] == "bearer" and d["expires_in"] == 604800 and d["access_token"]
    assert d["user"] == {"id": 1, "name": "Demo Owner", "phone": "+923000000001", "role": "owner"}
    assert d["shop"] == {"id": 1, "name": "ABC Traders (DEMO)"}


def test_login_accepts_the_usual_pakistani_way_of_writing_the_number(client):
    r = client.post(f"{API}/auth/login", json={"phone": "0300-0000001", "password": "demo-password"})
    assert r.status_code == 200


def test_wrong_password_and_unknown_number_give_the_same_answer(client):
    a = client.post(f"{API}/auth/login", json={"phone": "+923000000001", "password": "wrong"})
    b = client.post(f"{API}/auth/login", json={"phone": "+923009999999", "password": "demo-password"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"error": {"code": "wrong_login", "message": "Phone number or password is wrong",
                                              "details": {}}}


def test_no_token_or_bad_token_is_refused(client):
    assert client.get(f"{API}/products").status_code == 401
    r = client.get(f"{API}/products", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "not_logged_in"


def test_token_cannot_be_changed_to_another_shop(client, abc):
    """A token signed with a different secret (e.g. someone edited the shop_id) is refused."""
    import jwt
    fake = jwt.encode({"sub": "1", "shop_id": 2, "role": "owner", "exp": 9999999999}, "a-guessed-secret-that-is-not-the-real-one-000", algorithm="HS256")
    r = client.get(f"{API}/products", headers={"Authorization": f"Bearer {fake}"})
    assert r.status_code == 401


def test_me_keeps_the_login_after_refresh(client, abc):
    d = client.get(f"{API}/auth/me", headers=abc).json()
    assert d["user"]["phone"] == "+923000000001"
    s = d["shop"]
    assert s["name"] == "ABC Traders (DEMO)" and s["phone"] == "+924200000001" and s["plan"] == "retail"
    assert s["default_discount_regular_pct"] == 4.0 and isinstance(s["payment_details"], list)


def test_password_is_stored_scrambled(client):
    from sqlalchemy import text
    from app.db import engine
    with engine.connect() as c:
        h = c.execute(text("SELECT password_hash FROM users WHERE phone = '+923000000001'")).scalar()
    assert h.startswith("$2") and "demo-password" not in h


def test_shop_settings_change_and_bad_values_give_field_errors(client, abc):
    r = client.patch(f"{API}/shop", headers=abc, json={"show_tax_on_bill": False, "invoice_expiry_hours": 48})
    assert r.status_code == 200 and r.json()["show_tax_on_bill"] is False and r.json()["invoice_expiry_hours"] == 48
    client.patch(f"{API}/shop", headers=abc, json={"show_tax_on_bill": True, "invoice_expiry_hours": 24})
    r = client.patch(f"{API}/shop", headers=abc, json={"default_discount_regular_pct": 150})
    assert r.status_code == 422
    e = r.json()["error"]
    assert e["code"] == "invalid_data" and e["details"]["fields"][0]["field"] == "default_discount_regular_pct"
    assert e["details"]["fields"][0]["code"] == "too_big"


def test_payment_details_must_be_a_proper_list(client, abc):
    bad = client.patch(f"{API}/shop", headers=abc, json={"payment_details": [{"method": "cash", "account_title": "x",
                                                                               "account_number": "1"}]})
    assert bad.status_code == 422 and bad.json()["error"]["details"]["fields"][0]["field"] == "payment_details[0].method"


def test_plan_and_bill_numbers_cannot_be_changed_by_the_shopkeeper(client, abc):
    before = client.get(f"{API}/shop", headers=abc).json()
    client.patch(f"{API}/shop", headers=abc, json={"plan": "wholesale", "next_bill_no": 1})
    after = client.get(f"{API}/shop", headers=abc).json()
    assert after["plan"] == before["plan"] and after["next_bill_no"] == before["next_bill_no"]


def test_each_shop_sees_only_its_own_shop(client, abc, xyz):
    assert client.get(f"{API}/shop", headers=abc).json()["name"] == "ABC Traders (DEMO)"
    assert client.get(f"{API}/shop", headers=xyz).json()["name"] == "XYZ Electronics (DEMO)"
