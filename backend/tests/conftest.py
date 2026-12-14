"""Test setup: builds a FRESH database called shoppilot_pytest, runs the migrations, loads the demo
shops, and gives every test a client that talks to the app (no real server needed).

Run from the repo root:   py -m pytest
Needs a local PostgreSQL 16. Set TEST_ADMIN_URL if your postgres password is not "postgres":
    TEST_ADMIN_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/postgres
Without PostgreSQL (for example in GitHub Actions today) the database tests are SKIPPED, not failed,
and the tests in test_server_part.py still run.
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest

# The tests import the backend as "app" (as alembic and seed_demo do), so put backend/ on the path.
BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
# Week 4 tests reuse the helpers in test_bills.py ("from test_bills import ..."), so this folder too.
TESTS = Path(__file__).resolve().parent
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

ADMIN_URL = os.environ.get("TEST_ADMIN_URL", "postgresql://postgres:postgres@localhost:5432/postgres")
DB_NAME = "shoppilot_pytest"
_u = urlparse(ADMIN_URL)
TEST_DB_URL = f"postgresql+psycopg://{_u.username}:{_u.password}@{_u.hostname}:{_u.port or 5432}/{DB_NAME}"

# settings are read when the app is imported, so set them first
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["JWT_SECRET"] = "test-secret-only-for-automatic-tests-0123456789"
os.environ["DEMO_PASSWORD"] = "demo-password"


def _postgres_reachable() -> bool:
    try:
        psycopg.connect(ADMIN_URL, connect_timeout=3).close()
        return True
    except Exception:
        return False


POSTGRES_OK = _postgres_reachable()


def _fresh_database():
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {DB_NAME} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {DB_NAME}")
    from alembic import command
    from alembic.config import Config
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    cfg.attributes["database_url"] = TEST_DB_URL
    command.upgrade(cfg, "head")
    from app import seed_demo
    old = sys.argv
    sys.argv = ["seed_demo"]
    try:
        seed_demo.main()
    finally:
        sys.argv = old


@pytest.fixture(scope="session")
def client():
    if not POSTGRES_OK:
        pytest.skip("No PostgreSQL at TEST_ADMIN_URL, so the backend database tests are skipped")
    _fresh_database()
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


def _login(client, phone):
    r = client.post("/api/v1/auth/login", json={"phone": phone, "password": "demo-password"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def abc(client):
    """Headers for the owner of ABC Traders (DEMO)."""
    return _login(client, "+923000000001")


@pytest.fixture(scope="session")
def xyz(client):
    """Headers for the owner of XYZ Electronics (DEMO), the second shop."""
    return _login(client, "+923000000002")
