"""Staff: chat with organizers. See docs/API.md. Owner: FS1"""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from app.bot.buttons import tapped_label
from app.models.requests import Strict
from app.security import Staff, current_staff
from app.services import supabase

router = APIRouter(prefix="/conversations", tags=["chat"])


class ReplyIn(Strict):
    body: str = Field(min_length=1, max_length=4000)  # Telegram allows 4096
    reply_to: int | None = None


def _text(message: dict) -> str:
    """A tap is saved as a code, like "menu:home". Staff see the words on the button."""
    return tapped_label(message["body"] or "") if message.get("kind") == "button" else message["body"]


@router.get("")
def conversation_list(_: Staff = Depends(current_staff)) -> list[dict]:
    """Waiting first, then the newest."""
    messages, conv_rows = supabase.run_parallel(supabase.recent_messages, supabase.conversations)
    open_ids = [c["organizer_id"] for c in conv_rows if not c["archived_at"]]
    org_rows, proposals = supabase.run_parallel(
        lambda: supabase.rows_in("organizers", "id,contact_name,org_name,channel,channel_name,email", "id", open_ids),
        lambda: supabase.rows_in("requests", "id,code,name,status,organizer_id,submitted_at", "organizer_id", open_ids),
    )
    people = {o["id"]: o for o in org_rows}
    proposals.sort(key=lambda r: r["submitted_at"], reverse=True)
    items = []
    for organizer_id in open_ids:
        mine = [m for m in messages if m["organizer_id"] == organizer_id]
        if not mine:
            continue
        who = people.get(organizer_id) or {}
        channel = who.get("channel") or "telegram"
        # Before they tell us their contact name: the name on Facebook, or the email address (D-69)
        name = who.get("contact_name") or who.get("channel_name") or who.get("email") or ("New organizer" if channel != "telegram" else None)
        items.append({"organizer_id": organizer_id, "name": name, "org": who.get("org_name"), "channel": channel,
                      "waiting": any(m["needs_reply"] for m in mine), "last": _text(mine[0]), "at": mine[0]["created_at"],
                      "requests": [{k: r[k] for k in ("id", "code", "name", "status")} for r in proposals if r["organizer_id"] == organizer_id]})
    items.sort(key=lambda i: i["at"], reverse=True)
    items.sort(key=lambda i: not i["waiting"])
    return items


@router.get("/{organizer_id}/messages")
def message_list(organizer_id: UUID, _: Staff = Depends(current_staff)) -> list[dict]:
    oid = str(organizer_id)
    organizer, raw_rows = supabase.run_parallel(
        lambda: supabase.rows_in("organizers", "id,contact_name,channel_name,email", "id", [oid]),
        lambda: supabase.recent_messages(oid),
    )
    if not organizer:
        raise HTTPException(404, "not_found")
    rows = raw_rows[::-1]
    staff_ids = list({m["staff_id"] for m in rows if m.get("staff_id")})
    names = {s["user_id"]: s["display_name"] for s in supabase.rows_in("staff", "user_id,display_name", "user_id", staff_ids)}

    def who(m):
        if m["sender"] == "staff":
            return names.get(m["staff_id"]) or "Staff"
        if m["sender"] == "bot":
            return "Bot"
        return organizer[0]["contact_name"] or organizer[0].get("channel_name") or organizer[0].get("email") or "Organizer"

    return [{"id": m["id"], "sender": m["sender"], "who": who(m), "kind": m["kind"], "body": _text(m),
             "needs_reply": m["needs_reply"], "delivery": m["delivery"], "at": m["created_at"]} for m in rows]


@router.post("/{organizer_id}/messages")
def reply(organizer_id: UUID, body: ReplyIn, staff: Staff = Depends(current_staff)) -> dict:
    organizer = str(organizer_id)
    if supabase.organizer_address(organizer) is None:  # Telegram, Messenger or email (D-66)
        raise HTTPException(404, "not_found")
    answered = None
    if body.reply_to is not None:
        found = supabase.rows_in("messages", "id,organizer_id,request_id", "id", [body.reply_to])
        if not found or found[0]["organizer_id"] != organizer:  # never quote another organizer
            raise HTTPException(404, "not_found")
        answered = found[0]
    message_id = supabase.add_staff_message(organizer, staff.user_id, body.body, body.reply_to,
                                            answered["request_id"] if answered else None)
    if answered:
        supabase.mark_answered(answered["id"], organizer, staff.user_id)
    quiet = datetime.now(timezone.utc) + timedelta(hours=supabase.get_settings()["quiet_hours"])
    supabase.set_quiet_until(organizer, quiet.isoformat())
    return {"id": message_id}
