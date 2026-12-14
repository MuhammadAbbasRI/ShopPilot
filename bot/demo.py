"""
bot/demo.py - a WhatsApp-style chat page at /demo that runs the SAME shop flow as the WhatsApp bot
(bot/shop_flow.py): text or a recorded voice note -> AI parser -> matcher -> draft bill -> reply + PDF.

For demos and for testing without WhatsApp. It always works on the DEMO shop (BOT_DEMO_SHOP).
The page asks for an access code once (the server's DEMO_PASSWORD), so strangers cannot use it.

    GET  /demo                   the chat page
    POST /demo/api/message       {"session": "...", "text": "..."}            -> replies
    POST /demo/api/voice         form: session, audio (webm/ogg/m4a file)     -> heard text + replies
    GET  /demo/api/pdf/{pdf_id}  an invoice PDF made in this chat
"""
import hmac
import os
import secrets
from collections import OrderedDict
from pathlib import Path

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

router = APIRouter()
PAGE = Path(__file__).resolve().parent / "demo.html"
PDFS: "OrderedDict[str, tuple[str, bytes]]" = OrderedDict()   # last invoices made here (memory only)
MAX_PDFS = 100
MAX_AUDIO_BYTES = 3_000_000                                     # about 2-3 minutes of browser audio


def _check(key: str | None) -> None:
    expected = os.getenv("DEMO_PASSWORD", "")
    if not expected or not key or not hmac.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Access code galat hai")


def _sender(session: str) -> str:
    # Each browser tab is its own "shopkeeper" for questions like "which Kamran?".
    return "demo-" + "".join(ch for ch in session if ch.isalnum())[:40]


def _out(replies) -> list[dict]:
    out = []
    for r in replies:
        if r.text:
            out.append({"type": "text", "text": r.text})
        if r.pdf:
            pdf_id = secrets.token_urlsafe(12)
            PDFS[pdf_id] = (r.filename or "invoice.pdf", r.pdf)
            while len(PDFS) > MAX_PDFS:
                PDFS.popitem(last=False)
            out.append({"type": "pdf", "url": f"/demo/api/pdf/{pdf_id}", "filename": r.filename or "invoice.pdf",
                        "size_kb": round(len(r.pdf) / 1024)})
    return out


def _run(session: str, text: str, source: str) -> list[dict]:
    from bot.shop_flow import handle

    try:
        return _out(handle(_sender(session), text, source=source))
    except Exception as e:                     # same rule as the bot: always answer
        print("demo handle failed:", repr(e))
        return [{"type": "text", "text": "Maazrat, abhi kuch masla aa gaya. Thori der baad dobara bhejein."}]


@router.get("/demo", response_class=HTMLResponse, include_in_schema=False)
def page():
    return HTMLResponse(PAGE.read_text(encoding="utf-8"))


class MessageIn(BaseModel):
    session: str = Field(min_length=4, max_length=64)
    text: str = Field(min_length=1, max_length=2000)


@router.post("/demo/api/message", include_in_schema=False)
def message(body: MessageIn, x_demo_key: str | None = Header(default=None)):
    _check(x_demo_key)
    return {"replies": _run(body.session, body.text, "whatsapp_text")}


@router.post("/demo/api/voice", include_in_schema=False)
def voice(session: str = Form(min_length=4, max_length=64), audio: UploadFile = File(...),
          x_demo_key: str | None = Header(default=None)):
    _check(x_demo_key)
    from ai.groq_client import GroqError, transcribe
    from bot.messages import msg

    data = audio.file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        return {"heard": None, "replies": [{"type": "text", "text": msg("VOICE_TOO_LONG", seconds=120)}]}
    mime = (audio.content_type or "audio/webm").split(";")[0]
    ext = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3",
           "audio/wav": "wav", "audio/x-m4a": "m4a"}.get(mime, "webm")
    try:
        heard = transcribe(data, f"voice.{ext}", mime)
    except GroqError as e:
        print("demo transcribe failed:", e)
        heard = ""
    if not heard:
        return {"heard": None, "replies": [{"type": "text", "text": msg("VOICE_NOT_CLEAR")}]}
    return {"heard": heard, "replies": _run(session, heard, "whatsapp_voice")}


@router.get("/demo/api/pdf/{pdf_id}", include_in_schema=False)
def pdf(pdf_id: str):
    item = PDFS.get(pdf_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Ye PDF ab maujood nahi (server restart hua). Order dobara bhejein.")
    name, data = item
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})
