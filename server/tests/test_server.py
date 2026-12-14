"""
Tests for server/main.py. Run from the repo root:   py -m pytest
GitHub Actions runs them on every push; a failing test stops the deploy.
"""
import hashlib
import hmac
import importlib
import sys

import pytest
from fastapi.testclient import TestClient

BOT_SETTINGS = ("WA_VERIFY_TOKEN", "WA_APP_SECRET", "WA_ACCESS_TOKEN", "WA_PHONE_NUMBER_ID")


def start_server(monkeypatch, **settings) -> TestClient:
    """Start a fresh copy of the server with exactly these WhatsApp settings (empty means not set).
    Setting them to "" also stops a local .env file from filling them in."""
    for name in BOT_SETTINGS:
        monkeypatch.setenv(name, settings.get(name, ""))
    for module in ("server.main", "bot.webhook"):
        sys.modules.pop(module, None)
    return TestClient(importlib.import_module("server.main").app)


@pytest.fixture
def server_without_bot(monkeypatch):
    return start_server(monkeypatch)


@pytest.fixture
def server_with_bot(monkeypatch):
    return start_server(
        monkeypatch,
        WA_VERIFY_TOKEN="test-verify-token",
        WA_APP_SECRET="test-app-secret",
        WA_ACCESS_TOKEN="test-access-token",
        WA_PHONE_NUMBER_ID="123",
    )


def test_home_page(server_without_bot):
    r = server_without_bot.get("/")
    assert r.status_code == 200
    assert r.json()["health"] == "/health"


def test_health_shows_version_and_parts(server_without_bot, monkeypatch):
    r = server_without_bot.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"]
    assert body["parts"]["bot"].startswith("off, missing WA_VERIFY_TOKEN")


def test_health_shows_git_sha_when_set(monkeypatch):
    monkeypatch.setenv("GIT_SHA", "abc1234")
    client = start_server(monkeypatch)
    assert client.get("/health").json()["version"] == "abc1234"


def test_bot_stays_off_without_settings(server_without_bot):
    assert server_without_bot.get("/bot/webhook").status_code == 404


def test_bot_webhook_is_mounted_with_settings(server_with_bot):
    assert server_with_bot.get("/health").json()["parts"]["bot"] == "on at /bot/webhook"

    # Meta's one-time check when the callback URL is saved in the Meta app.
    ok = server_with_bot.get(
        "/bot/webhook",
        params={"hub.mode": "subscribe", "hub.verify_token": "test-verify-token", "hub.challenge": "42"},
    )
    assert ok.status_code == 200 and ok.text == "42"

    wrong = server_with_bot.get(
        "/bot/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"}
    )
    assert wrong.status_code == 403


def test_bot_webhook_rejects_unsigned_messages(server_with_bot):
    r = server_with_bot.post("/bot/webhook", content=b'{"entry": []}', headers={"X-Hub-Signature-256": "sha256=bad"})
    assert r.status_code == 401


def test_sample_invoice_pdf(server_without_bot):
    try:
        import weasyprint  # noqa: F401
    except OSError:
        pytest.skip("Pango not installed (see pdf/README.md)")
    r = server_without_bot.get("/pdf/sample.pdf", params={"status": "sent"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert server_without_bot.get("/pdf/sample.pdf", params={"status": "nonsense"}).status_code == 404


def test_bot_webhook_accepts_signed_messages(server_with_bot):
    body = b'{"entry": []}'
    signature = "sha256=" + hmac.new(b"test-app-secret", body, hashlib.sha256).hexdigest()
    r = server_with_bot.post("/bot/webhook", content=body, headers={"X-Hub-Signature-256": signature})
    assert r.status_code == 200
