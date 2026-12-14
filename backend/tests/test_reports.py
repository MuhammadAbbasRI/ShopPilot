"""WBS Week 4 (Ali): Dashboard data.
"Serve bill history, khata, daily and weekly sales and top products to the dashboard."
(Bill history = GET /bills and khata = GET /customers/{id}/khata are tested in test_bills.py.)
"""
from datetime import date, timedelta

from test_bills import API, _ready_bill, _sample


def _summary(client, h, period="today"):
    r = client.get(f"{API}/reports/summary?period={period}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_summary_counts_a_new_sale_and_payment(client, abc):
    before = _summary(client, abc)
    assert set(before) == set(_sample("report_summary.response"))
    b = _ready_bill(client, abc, qty=3)
    client.post(f"{API}/bills/{b['id']}/confirm", headers=abc)
    client.post(f"{API}/bills/{b['id']}/payments", headers=abc, json={"amount": 2000, "method": "cash"})
    after = _summary(client, abc)
    assert after["bills_confirmed"] == before["bills_confirmed"] + 1
    assert after["sales_total"] == round(before["sales_total"] + b["total"], 2)
    assert after["discount_total"] == round(before["discount_total"] + b["discount_total"], 2)
    assert after["money_received"] == round(before["money_received"] + 2000, 2)
    assert after["from"] == after["to"]


def test_summary_matches_the_other_reports(client, abc):
    s = _summary(client, abc)
    assert s["unpaid_total_all_customers"] == client.get(f"{API}/reports/unpaid", headers=abc).json()["total"]
    assert s["stock_alerts"] == client.get(f"{API}/alerts/low-stock", headers=abc).json()["counts"]
    week, month = _summary(client, abc, "week"), _summary(client, abc, "month")
    assert week["sales_total"] >= s["sales_total"] and month["to"] == s["to"] and month["from"].endswith("-01")
    assert (date.fromisoformat(week["to"]) - date.fromisoformat(week["from"])).days == 6
    assert client.get(f"{API}/reports/summary?period=year", headers=abc).status_code == 422


def test_sales_by_day_lists_every_day(client, abc):
    r = client.get(f"{API}/reports/sales-by-day", headers=abc).json()
    assert set(r) == set(_sample("report_sales_by_day.response"))
    days = [d["date"] for d in r["days"]]
    assert len(days) == 7 and days[0] == r["from"] and days[-1] == r["to"]
    assert all((date.fromisoformat(b) - date.fromisoformat(a)).days == 1 for a, b in zip(days, days[1:]))
    today = _summary(client, abc)
    assert r["days"][-1]["sales_total"] == today["sales_total"] and r["days"][-1]["bills"] == today["bills_confirmed"]
    old = client.get(f"{API}/reports/sales-by-day?from=2020-01-01&to=2020-01-03", headers=abc).json()
    assert [d["sales_total"] for d in old["days"]] == [0.0, 0.0, 0.0]
    assert client.get(f"{API}/reports/sales-by-day?from=2020-01-05&to=2020-01-01", headers=abc).status_code == 422
    assert client.get(f"{API}/reports/sales-by-day?from=2020-01-01&to=2022-01-01", headers=abc).status_code == 422


def test_top_products_biggest_first(client, abc):
    r = client.get(f"{API}/reports/top-products?limit=3", headers=abc).json()
    assert set(r) == set(_sample("report_top_products.response"))
    assert 1 <= len(r["items"]) <= 3
    assert set(r["items"][0]) == set(_sample("report_top_products.response")["items"][0])
    totals = [i["sales_total"] for i in r["items"]]
    assert totals == sorted(totals, reverse=True)
    assert client.get(f"{API}/reports/top-products?limit=500", headers=abc).status_code == 422


def test_unpaid_biggest_first_with_oldest_bill(client, abc):
    r = client.get(f"{API}/reports/unpaid", headers=abc).json()
    assert set(r) == set(_sample("report_unpaid.response"))
    assert r["items"] and set(r["items"][0]) == set(_sample("report_unpaid.response")["items"][0])
    balances = [i["balance"] for i in r["items"]]
    assert balances == sorted(balances, reverse=True) and all(b > 0 for b in balances)
    assert r["total"] == round(sum(balances), 2)
    first = r["items"][0]
    assert first["oldest_unpaid_bill_no"] is not None and date.fromisoformat(first["oldest_unpaid_since"])


def test_each_shop_sees_only_its_own_numbers(client, abc, xyz):
    abc_unpaid = {i["customer"]["id"] for i in client.get(f"{API}/reports/unpaid", headers=abc).json()["items"]}
    xyz_unpaid = {i["customer"]["id"] for i in client.get(f"{API}/reports/unpaid", headers=xyz).json()["items"]}
    assert not (abc_unpaid & xyz_unpaid)
    abc_top = {i["product_id"] for i in client.get(f"{API}/reports/top-products?limit=50", headers=abc).json()["items"]}
    xyz_top = {i["product_id"] for i in client.get(f"{API}/reports/top-products?limit=50", headers=xyz).json()["items"]}
    assert not (abc_top & xyz_top)
    week_ago = (date.today() - timedelta(days=3)).isoformat()
    assert client.get(f"{API}/reports/sales-by-day?from={week_ago}", headers=xyz).status_code == 200
