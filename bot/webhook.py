# webhook.py - ShopPilot WhatsApp webhook, first version for the TEST number.
# Run:  py -m uvicorn webhook:app --port 8000
import hashlib
import hmac
import json
import os

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response

load_dotenv()

VERIFY_TOKEN = os.environ["WA_VERIFY_TOKEN"]
APP_SECRET = os.environ["WA_APP_SECRET"]
ACCESS_TOKEN = os.environ["WA_ACCESS_TOKEN"]
PHONE_NUMBER_ID = os.environ["WA_PHONE_NUMBER_ID"]
GRAPH = "https://graph.facebook.com/" + os.environ.get("WA_GRAPH_VERSION", "v25.0")

app = FastAPI()
seen_ids: set[str] = set()


@app.get("/webhook")
def verify(request: Request):
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == VERIFY_TOKEN:
        return Response(content=q.get("hub.challenge", ""), media_type="text/plain")
    raise HTTPException(status_code=403)


@app.post("/webhook")
async def receive(request: Request, tasks: BackgroundTasks):
    body = await request.body()
    expected = "sha256=" + hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=401)
    data = json.loads(body)
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                if msg["id"] in seen_ids:
                    continue
                seen_ids.add(msg["id"])
                tasks.add_task(handle_message, msg)
            for status in value.get("statuses", []):
                print("status:", status.get("status"), status.get("errors", ""))
    return {"ok": True}


async def handle_message(msg: dict) -> None:
    sender = msg.get("from")
    kind = msg.get("type")
    if kind == "text":
        print("text from", sender, ":", msg["text"]["body"])
        await send_text(sender, "Order mil gaya. Ye kis customer ka hai? Naam likhein, jaise: Bilal Model Town")
    else:
        print("other type from", sender, ":", kind)


async def send_text(to: str, text: str) -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(
            f"{GRAPH}/{PHONE_NUMBER_ID}/messages",
            headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
            json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}},
        )
        print("send:", r.status_code, r.text)