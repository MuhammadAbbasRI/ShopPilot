"""
server/main.py - the one ShopPilot app that runs on the test server.
Owner: Abdul Hannan (WBS task "Repo and test server", Week 1).

It joins every part of the project into one FastAPI app. Each part stays in its own folder;
this file only switches the parts on.

Run it on your laptop, from the repo root (not from inside a folder):
    py -m uvicorn server.main:app --reload --port 8000
then open http://localhost:8000/health

Adding your part: import its FastAPI app or router below and mount it, as the bot is mounted.
Import with the folder name (from bot.messages import msg), because the server runs from the repo root.
"""
import os
from datetime import datetime, timezone

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response

load_dotenv()

# GitHub Actions bakes the commit id into the Docker image, so /health shows which push is live.
VERSION = os.getenv("GIT_SHA", "dev")
STARTED_AT = datetime.now(timezone.utc).isoformat(timespec="seconds")

app = FastAPI(title="ShopPilot", version=VERSION)
parts: dict[str, str] = {}

# --- Sarab's WhatsApp webhook (bot/webhook.py) -------------------------------------------------
# It needs the WhatsApp settings, so it is switched on only when all of them are set.
# On the test server they are App Settings in Azure, never in the repo.
# Meta's callback URL is then  https://<test server>/bot/webhook
BOT_SETTINGS = ("WA_VERIFY_TOKEN", "WA_APP_SECRET", "WA_ACCESS_TOKEN", "WA_PHONE_NUMBER_ID")
missing = [name for name in BOT_SETTINGS if not os.getenv(name)]
if missing:
    parts["bot"] = "off, missing " + ", ".join(missing)
else:
    from bot.webhook import app as bot_app

    app.mount("/bot", bot_app)
    parts["bot"] = "on at /bot/webhook"


# --- Ali's backend API (backend/app) ------------------------------------------------------------
# Login, shop, products, stock, customers. It needs a database and a token secret, so it is
# switched on only when both are set (on the test server: Azure App Settings, never in the repo).
# Requests are then at  https://<test server>/api/v1/...   and the docs at  /api/v1/docs
BACKEND_SETTINGS = ("DATABASE_URL", "JWT_SECRET")
missing = [name for name in BACKEND_SETTINGS if not os.getenv(name)]
if missing:
    parts["backend"] = "off, missing " + ", ".join(missing)
else:
    from backend.app.main import create_app

    app.mount("/api/v1", create_app(prefix=""))
    parts["backend"] = "on at /api/v1"

    # The /demo chat page: the bot's AI order flow in a browser, for demos without WhatsApp.
    # It needs the backend (database) and an access code (DEMO_PASSWORD).
    if os.getenv("DEMO_PASSWORD"):
        from bot.demo import router as demo_router

        app.include_router(demo_router)
        parts["demo"] = "on at /demo"
    else:
        parts["demo"] = "off, missing DEMO_PASSWORD"


@app.get("/")
def home():
    return {"name": "ShopPilot test server", "health": "/health", "api_docs": "/docs"}


@app.api_route("/health", methods=["GET", "HEAD"])   # HEAD too: uptime monitors use it
def health():
    """Used by GitHub Actions after every deploy, and by anyone checking the server is up."""
    return {"status": "ok", "version": VERSION, "started_at": STARTED_AT, "parts": parts}


# --- Hannan's invoice PDF on demo data ----------------------------------------------------------
# A public link to a sample invoice, so the team can open it on a phone and Sarab can test sending
# a PDF on WhatsApp before Ali's real GET /bills/{id}/pdf exists. Demo data only.
# Example: /pdf/sample.pdf?status=sent   (statuses: see pdf/preview.py)
@app.get("/pdf/sample.pdf")
def sample_invoice(status: str = "sent"):
    from pdf.invoice import make_invoice_pdf
    from pdf.preview import sample_bills, sample_shop

    bills = sample_bills()
    if status not in bills:
        raise HTTPException(status_code=404, detail="status must be one of: " + ", ".join(bills))
    return Response(
        make_invoice_pdf(bills[status], sample_shop()),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="invoice_{status}.pdf"'},
    )
