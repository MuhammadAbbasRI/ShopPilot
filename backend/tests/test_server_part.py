"""The backend inside the one ShopPilot server (server/main.py). No database needed, so these run
everywhere, also in GitHub Actions."""
import importlib
import sys

from fastapi.testclient import TestClient

BOT_SETTINGS = ("WA_VERIFY_TOKEN", "WA_APP_SECRET", "WA_ACCESS_TOKEN", "WA_PHONE_NUMBER_ID")


def start_server(monkeypatch, database_url: str, jwt_secret: str) -> TestClient:
    """A fresh copy of server/main.py with these settings ("" means not set; it also stops a local
    .env file from filling them in). The bot stays off."""
    for name in BOT_SETTINGS:
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("JWT_SECRET", jwt_secret)
    for module in [m for m in sys.modules if m == "server.main" or m.startswith("backend.app")]:
        sys.modules.pop(module)
    return TestClient(importlib.import_module("server.main").app)


def test_backend_stays_off_without_settings(monkeypatch):
    client = start_server(monkeypatch, database_url="", jwt_secret="")
    assert client.get("/health").json()["parts"]["backend"] == "off, missing DATABASE_URL, JWT_SECRET"
    assert client.get("/api/v1/openapi.json").status_code == 404


def test_backend_is_mounted_at_api_v1(monkeypatch):
    # Building the app does not connect to the database, so any address works here.
    client = start_server(monkeypatch, database_url="postgresql+psycopg://u:p@localhost:1/none",
                          jwt_secret="test-secret-only-for-automatic-tests-0123456789")
    health = client.get("/health").json()
    assert health["status"] == "ok"                       # the server's own /health still works
    assert health["parts"]["backend"] == "on at /api/v1"
    spec = client.get("/api/v1/openapi.json")
    assert spec.status_code == 200
    paths = spec.json()["paths"]
    for path in ("/auth/login", "/shop", "/products", "/customers", "/alerts/low-stock"):
        assert path in paths, path



def test_backend_docs_page_opens(monkeypatch):
    client = start_server(monkeypatch, database_url="postgresql+psycopg://u:p@localhost:1/none",
                          jwt_secret="test-secret-only-for-automatic-tests-0123456789")
    r = client.get("/api/v1/docs")
    assert r.status_code == 200 and "swagger" in r.text.lower()
