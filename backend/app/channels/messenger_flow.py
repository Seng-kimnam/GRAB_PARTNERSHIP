"""What we do with one Messenger event. It turns the event into Telegram's format, so bot/handlers.py does the rest (D-69).

Meta's format: entry[].messaging[] with sender.id, and a message or a postback (a tap on a card).
"""
from typing import Any
from urllib.parse import unquote, urlsplit

from app.bot import handlers, messages
from app.services import limits, messenger, supabase


def _file_name(url: str) -> str:
    name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    return name if name.lower().endswith(".pdf") else "proposal.pdf"


def _messages(message: dict[str, Any]) -> list[dict[str, Any]]:
    """The same message as Telegram would send it. Several files become one message each, in one group."""
    text = str(message.get("text") or "")
    files = [a for a in message.get("attachments") or [] if isinstance(a, dict) and a.get("type") != "fallback"]  # a link preview
    if not files:
        return [{"text": text}]
    out: list[dict[str, Any]] = []
    for file in files:
        kind, url = file.get("type"), str((file.get("payload") or {}).get("url") or "")
        if kind == "audio":
            out.append({"voice": True})
        elif kind == "location":
            out.append({"location": True})
        elif kind == "file" and url:
            out.append({"document": {"file_id": url, "file_name": _file_name(url)}})
        else:
            out.append({"photo": True})
    if len(out) > 1:
        for item in out:
            item["media_group_id"] = str(message.get("mid") or "")
    return out


def handle(event: dict) -> None:
    psid = str((event.get("sender") or {}).get("id") or "")
    message = event.get("message") if isinstance(event.get("message"), dict) else {}
    tap = message.get("quick_reply") or event.get("postback")
    if not psid or message.get("is_echo") or not (message or tap):
        return  # an echo of our own reply, or a read receipt
    allowed = limits.check_message_limit(f"messenger:{psid}")  # the same limit as on Telegram (D-64)
    if allowed != "ok":
        if allowed == "tell":
            messenger.send_text(psid, messages.TOO_FAST)
        return
    organizer = supabase.channel_organizer("messenger", psid)
    if not organizer.get("channel_name"):
        name = messenger.get_name(psid)
        if name:
            supabase.set_channel_name(organizer["id"], name)

    if isinstance(tap, dict):
        # "12|menu:home": the id of our message, then the same callback data as on Telegram
        number, _, data = str(tap.get("payload") or "").rpartition("|")
        handlers.on_button(data, organizer, None, int(number) if number.isdecimal() else None)
        return
    for item in _messages(message):
        handlers.on_message(item, organizer, None)
