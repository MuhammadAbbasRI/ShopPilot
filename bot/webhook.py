# webhook.py - ShopPilot WhatsApp webhook: text and voice orders -> AI -> draft bill -> PDF.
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
    """Text and voice notes go through the shop flow (bot/shop_flow.py); other kinds get a short answer."""
    import asyncio

    from bot.messages import msg as reply_text
    from bot.shop_flow import handle, is_allowed, not_allowed_reply, use_daily_limit

    sender = msg.get("from")
    kind = msg.get("type")
    try:
        if not await asyncio.to_thread(is_allowed, sender):      # strangers: no AI, one short reply a day
            print("not allowed:", sender, kind)
            answer = not_allowed_reply(sender)
            if answer:
                await send_text(sender, answer)
            return
        ok, answer = use_daily_limit(sender)                       # numbers with a daily limit
        if not ok:
            print("daily limit reached:", sender)
            if answer:
                await send_text(sender, answer)
            return
        if kind == "text":
            message, source = msg["text"]["body"], "whatsapp_text"
            print("text from", sender, ":", message)
        elif kind == "audio":
            message, source = await voice_to_text(sender, msg["audio"]["id"]), "whatsapp_voice"
            if not message:
                return
        elif kind == "image":
            await send_text(sender, reply_text("PHOTO_NOT_SUPPORTED"))
            return
        else:
            print("other type from", sender, ":", kind)
            return
        replies = await asyncio.to_thread(handle, sender, message, source=source, wa_message_id=msg.get("id"))
        for r in replies:
            if r.text:
                await send_text(sender, r.text)
            if r.pdf:
                await send_document(sender, r.pdf, r.filename or "invoice.pdf")
    except Exception as e:                     # never leave the shopkeeper without an answer
        print("handle_message failed:", repr(e))
        await send_text(sender, "Maazrat, abhi kuch masla aa gaya. Thori der baad dobara bhejein.")


async def voice_to_text(sender: str, media_id: str) -> str:
    """Download the voice note from WhatsApp and turn it into text with Groq Whisper."""
    import asyncio

    from ai.groq_client import GroqError, transcribe
    from bot.messages import SETTINGS, msg as reply_text

    audio = await download_media(media_id)
    # WhatsApp voice notes are Opus at about 16 kbit/s: 2 minutes is roughly 250 KB.
    if len(audio) > SETTINGS["VOICE_MAX_SECONDS"] * 2500:
        await send_text(sender, reply_text("VOICE_TOO_LONG", seconds=SETTINGS["VOICE_MAX_SECONDS"]))
        return ""
    try:
        heard = await asyncio.to_thread(transcribe, audio)
    except GroqError as e:
        print("transcribe failed:", e)
        heard = ""
    if not heard:
        await send_text(sender, reply_text("VOICE_NOT_CLEAR"))
        return ""
    print("voice from", sender, ":", heard)
    await send_text(sender, f"🎙️ Suna: {heard}")
    return heard


async def download_media(media_id: str) -> bytes:
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    async with httpx.AsyncClient(timeout=30) as client:
        info = await client.get(f"{GRAPH}/{media_id}", headers=headers)
        info.raise_for_status()
        r = await client.get(info.json()["url"], headers=headers)
        r.raise_for_status()
        return r.content


async def send_text(to: str, text: str) -> None:
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(
            f"{GRAPH}/{PHONE_NUMBER_ID}/messages",
            headers={"Authorization": f"Bearer {ACCESS_TOKEN}"},
            json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text[:4096]}},
        )
        print("send:", r.status_code, r.text[:300])


async def send_document(to: str, pdf: bytes, filename: str) -> None:
    """Upload the PDF to WhatsApp, then send it as a document."""
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    async with httpx.AsyncClient(timeout=30) as client:
        up = await client.post(f"{GRAPH}/{PHONE_NUMBER_ID}/media", headers=headers,
                               data={"messaging_product": "whatsapp", "type": "application/pdf"},
                               files={"file": (filename, pdf, "application/pdf")})
        if up.status_code != 200:
            print("media upload:", up.status_code, up.text[:300])
            return
        r = await client.post(f"{GRAPH}/{PHONE_NUMBER_ID}/messages", headers=headers, json={
            "messaging_product": "whatsapp", "to": to, "type": "document",
            "document": {"id": up.json()["id"], "filename": filename}})
        print("send document:", r.status_code, r.text[:300])
