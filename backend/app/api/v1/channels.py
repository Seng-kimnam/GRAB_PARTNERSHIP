"""Facebook Messenger webhook and the email poll (D-66, docs/CHANNELS.md). Owner: FS3"""
import json

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from app.channels import email_flow, messenger_flow
from app.config import settings
from app.security import same_secret
from app.services import messenger, supabase

router = APIRouter(tags=["channels"])


@router.get("/webhooks/messenger", response_class=PlainTextResponse)
def messenger_verify(
    mode: str = Query(default="", alias="hub.mode"),
    token: str = Query(default="", alias="hub.verify_token"),
    challenge: str = Query(default="", alias="hub.challenge"),
) -> str:
    """Meta calls this once when you save the webhook in the Meta app."""
    expected = settings().messenger_verify_token
    if not expected or mode != "subscribe" or not same_secret(token, expected):
        raise HTTPException(403)
    return challenge


@router.post("/webhooks/messenger")
async def messenger_receive(request: Request, tasks: BackgroundTasks,
                            x_hub_signature_256: str = Header(default="")) -> dict:
    if not settings().messenger_app_secret:
        raise HTTPException(404)  # Messenger is off
    body = await request.body()
    if not messenger.signature_ok(body, x_hub_signature_256):
        raise HTTPException(403)
    try:
        update = json.loads(body)
    except ValueError:
        raise HTTPException(400) from None
    if not isinstance(update, dict) or update.get("object") != "page":
        raise HTTPException(400)
    for entry in update.get("entry") or []:
        for event in (entry.get("messaging") or []) if isinstance(entry, dict) else []:
            event = event if isinstance(event, dict) else {}
            mid = str((event.get("message") or event.get("postback") or {}).get("mid") or "")
            if not mid or not supabase.save_channel_update("messenger", mid):
                continue  # not a message or a tap, or Meta sent it before
            # answer Meta fast, then do the work
            tasks.add_task(messenger_flow.handle, event)
    return {"ok": True}


@router.post("/internal/poll-email")
def poll_email(x_cron_secret: str = Header(default="")) -> dict:
    if not same_secret(x_cron_secret, settings().cron_secret):
        raise HTTPException(403)
    return {"ok": True, "mails": email_flow.poll()}
