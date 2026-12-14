"""The weekly WhatsApp summary for each shop owner (WBS Week 4: Payments and jobs).

Words and blanks: Sarab's template "weekly_summary" in bot/messages.py:
  "Haftawar hisaab: {{1}} ({{2}}). Bill: {{3}}, sale Rs {{4}}, wusooli Rs {{5}}, sab customers ka baqi Rs {{6}}. ..."
  {{1}} shop name, {{2}} week dates, {{3}} bills confirmed, {{4}} sales total, {{5}} money received, {{6}} unpaid total

Rules:
- only shops with weekly_summary_enabled = true, to the shop's active owner;
- at most one summary per shop in 6 days (a repeated timer run sends nothing new);
- without the WhatsApp settings (or without send=True) nothing is sent: the summaries are only worked out (dry run).
A template needs Meta's approval first (Sarab, WBS "Live number").
"""
from datetime import date, timedelta

import httpx
from sqlalchemy import text

from ..config import settings
from . import reports, sarab_messages


def week_text(d_from: date, d_to: date) -> str:
    """'1-7 Dec', or '28 Nov-4 Dec' when the week crosses a month."""
    if d_from.month == d_to.month:
        return f"{d_from.day}-{d_to.day} {d_to:%b}"
    return f"{d_from.day} {d_from:%b}-{d_to.day} {d_to:%b}"


def build(conn, today: date | None = None) -> list[dict]:
    today = today or reports.today_pk(conn)
    d_from, d_to = reports.period_range("week", today)
    shops = conn.execute(text("""
        SELECT s.id, s.name, u.phone,
               EXISTS (SELECT 1 FROM message_log m WHERE m.shop_id = s.id AND m.direction = 'out'
                       AND m.template_name = :tpl AND m.created_at > now() - interval '6 days') AS sent_recently
        FROM shops s
        JOIN LATERAL (SELECT phone FROM users WHERE shop_id = s.id AND role = 'owner' AND is_active
                      ORDER BY id LIMIT 1) u ON true
        WHERE s.is_active AND s.weekly_summary_enabled ORDER BY s.id"""),
        {"tpl": settings.weekly_summary_template}).mappings().all()
    out = []
    for s in shops:
        n = reports.summary(conn, s["id"], d_from, d_to)
        params = [s["name"], week_text(d_from, d_to), str(n["bills_confirmed"]), sarab_messages.rs(n["sales_total"]),
                  sarab_messages.rs(n["money_received"]), sarab_messages.rs(n["unpaid_total_all_customers"])]
        out.append({"shop_id": s["id"], "shop": s["name"], "to": s["phone"], "params": params,
                    "sent_recently": s["sent_recently"]})
    return out


def send_template(client: httpx.Client, to: str, params: list[str]) -> str:
    """Send Sarab's approved template through the WhatsApp Cloud API. Returns WhatsApp's message id."""
    r = client.post(
        f"https://graph.facebook.com/{settings.wa_graph_version}/{settings.wa_phone_number_id}/messages",
        headers={"Authorization": f"Bearer {settings.wa_access_token}"},
        json={"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template",
              "template": {"name": settings.weekly_summary_template,
                           "language": {"code": settings.weekly_summary_language},
                           "components": [{"type": "body",
                                           "parameters": [{"type": "text", "text": p} for p in params]}]}},
        timeout=20)
    r.raise_for_status()
    return r.json()["messages"][0]["id"]


def run(conn, send: bool = False, client: httpx.Client | None = None, today: date | None = None) -> dict:
    """Work out every summary; send them only if send=True and the WhatsApp settings are there."""
    can_send = bool(settings.wa_access_token and settings.wa_phone_number_id)
    items = build(conn, today)
    results = []
    own_client = client is None and send and can_send
    client = client or (httpx.Client() if own_client else None)
    try:
        for it in items:
            status = "dry_run"
            if it["sent_recently"]:
                status = "skipped_already_sent"
            elif send and can_send:
                try:
                    wa_id = send_template(client, it["to"], it["params"])
                    conn.execute(text("""
                        INSERT INTO message_log (shop_id, direction, wa_message_id, counterpart_phone, message_type,
                                                 template_name, status)
                        VALUES (:sid, 'out', :wa, :to, 'template', :tpl, 'sent')"""),
                        {"sid": it["shop_id"], "wa": wa_id, "to": it["to"], "tpl": settings.weekly_summary_template})
                    status = "sent"
                except httpx.HTTPError as e:
                    status = f"failed: {type(e).__name__}"
            results.append({"shop": it["shop"], "params": it["params"], "status": status})
    finally:
        if own_client:
            client.close()
    return {"sending": bool(send and can_send), "shops": results}
