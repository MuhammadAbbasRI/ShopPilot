"""WBS Week 4 (Ali): Payments and jobs - the timer, expiry and the weekly WhatsApp summary.
Nothing is really sent: WhatsApp is replaced by a fake (httpx.MockTransport) that records the request."""
import json
from datetime import date

import httpx
import pytest
from sqlalchemy import text

from test_bills import API, _ready_bill


@pytest.fixture
def jobs_secret(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "jobs_secret", "test-jobs-secret-0123456789")
    return "test-jobs-secret-0123456789"


def test_jobs_request_is_hidden_without_a_secret(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "jobs_secret", "")
    assert client.post(f"{API}/jobs/expire-bills").status_code == 404


def test_jobs_need_the_right_secret(client, jobs_secret):
    assert client.post(f"{API}/jobs/expire-bills").status_code == 403
    assert client.post(f"{API}/jobs/expire-bills", headers={"X-Jobs-Secret": "wrong"}).status_code == 403
    r = client.post(f"{API}/jobs/nothing", headers={"X-Jobs-Secret": jobs_secret})
    assert r.status_code == 404


def test_timer_expires_old_invoices(client, abc, jobs_secret):
    from app.db import engine
    b = _ready_bill(client, abc)
    with engine.begin() as conn:
        conn.execute(text("UPDATE bills SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": b["id"]})
    r = client.post(f"{API}/jobs/expire-bills", headers={"X-Jobs-Secret": jobs_secret})
    assert r.status_code == 200 and r.json()["expired"] >= 1
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM bills WHERE id = :id"), {"id": b["id"]}).scalar() == "expired"


def test_week_dates_text():
    from app.services.weekly_summary import week_text
    assert week_text(date(2026, 12, 1), date(2026, 12, 7)) == "1-7 Dec"
    assert week_text(date(2026, 11, 28), date(2026, 12, 4)) == "28 Nov-4 Dec"


def test_weekly_summary_fills_sarabs_template_in_order(client, abc):
    from app.db import engine
    from app.services import weekly_summary
    with engine.begin() as conn:
        items = {i["shop"]: i for i in weekly_summary.build(conn)}
        week = client.get(f"{API}/reports/summary?period=week", headers=abc).json()
    abc_item = items["ABC Traders (DEMO)"]
    assert abc_item["to"] == "+923000000001"
    name, dates, bills, sales, received, unpaid = abc_item["params"]
    assert name == "ABC Traders (DEMO)" and bills == str(week["bills_confirmed"])
    assert sales == f"{week['sales_total']:,.0f}" or sales == f"{week['sales_total']:,.2f}"
    assert unpaid.replace(",", "").replace(".", "").isdigit()
    try:
        from bot.messages import TEMPLATES
        assert len(TEMPLATES["weekly_summary"]["params"]) == len(abc_item["params"])
    except ImportError:
        pass


def test_without_whatsapp_settings_nothing_is_sent(client, monkeypatch):
    from app.config import settings
    from app.db import engine
    from app.services import weekly_summary
    monkeypatch.setattr(settings, "wa_access_token", "")
    with engine.begin() as conn:
        r = weekly_summary.run(conn, send=True)
    assert r["sending"] is False and {s["status"] for s in r["shops"]} <= {"dry_run", "skipped_already_sent"}


def test_weekly_summary_is_sent_once_a_week(client, monkeypatch):
    from app.config import settings
    from app.db import engine
    from app.services import weekly_summary
    monkeypatch.setattr(settings, "wa_access_token", "fake-token")
    monkeypatch.setattr(settings, "wa_phone_number_id", "123")
    sent = []

    def fake_whatsapp(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        assert request.headers["Authorization"] == "Bearer fake-token" and request.url.path.endswith("/123/messages")
        return httpx.Response(200, json={"messages": [{"id": f"wamid.FAKE{len(sent)}-{id(request)}"}]})

    with httpx.Client(transport=httpx.MockTransport(fake_whatsapp)) as fake, engine.begin() as conn:
        first = weekly_summary.run(conn, send=True, client=fake)
    assert first["sending"] is True and sent
    msg = sent[0]
    assert msg["type"] == "template" and msg["template"]["name"] == "weekly_summary"
    assert msg["template"]["language"]["code"] == "ur" and len(msg["template"]["components"][0]["parameters"]) == 6
    assert msg["to"].isdigit()
    with engine.connect() as conn:
        logged = conn.execute(text("SELECT count(*) FROM message_log WHERE template_name = 'weekly_summary' "
                                   "AND direction = 'out'")).scalar()
    assert logged == len(sent)
    with httpx.Client(transport=httpx.MockTransport(fake_whatsapp)) as fake, engine.begin() as conn:
        second = weekly_summary.run(conn, send=True, client=fake)
    assert {s["status"] for s in second["shops"]} == {"skipped_already_sent"} and len(sent) == logged


def test_shop_can_switch_the_summary_off(client):
    from app.db import engine
    from app.services import weekly_summary
    with engine.begin() as conn:
        conn.execute(text("UPDATE shops SET weekly_summary_enabled = false WHERE name = 'XYZ Electronics (DEMO)'"))
        names = [i["shop"] for i in weekly_summary.build(conn)]
        conn.execute(text("UPDATE shops SET weekly_summary_enabled = true WHERE name = 'XYZ Electronics (DEMO)'"))
    assert "XYZ Electronics (DEMO)" not in names and "ABC Traders (DEMO)" in names


def test_jobs_command_line_usage():
    from app import jobs
    assert jobs.main(["jobs"]) == 2 and jobs.main(["jobs", "weekly-summary", "--loud"]) == 2
