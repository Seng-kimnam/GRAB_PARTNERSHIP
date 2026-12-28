"""Email: after the AI read, ask the missing details, show the summary, then YES sends it. Messenger uses the Telegram
steps in bot/handlers.py (D-69).

Plain texts only, so there are no buttons. It uses the same parsers and texts as the Telegram bot (bot/draft_flow.py,
bot/parse_answers.py). Steps are saved in conversations.step: ch_contact, ch_details, ch_confirm.
"""
import re
from datetime import datetime, timezone
from typing import Any

from app.bot import draft_flow, messages, parse_answers, store
from app.channels.outbox import say
from app.services import limits, supabase

CONTACT_FIELDS = ("contact_name", "org_name", "phone")
CONTACT_PROMPTS = {"contact_name": messages.ASK_NAME, "org_name": messages.ASK_ORGANIZATION, "phone": messages.ASK_PHONE}
YES = {"yes", "y", "ok", "okay", "confirm", "send", "send it", "yes please", "yes, please", "yes, send it"}
NO = {"no", "n", "cancel", "stop"}


# The whole email is only a thank you. "Ok, thank you" is not here: it can be a yes to an offer
_THANKS = re.compile(
    r"(?:(?:thank you|thanks|thank u|thx|ty|tnx|many thanks)(?: (?:so|very) much| a lot| again)*"
    r"(?: for (?:your|the|this|all your)(?: (?:quick|fast|kind|prompt|great))*"
    r" (?:response|reply|answer|help|support|update|time|email|message|confirmation|information|info|consideration))?"
    r"(?: (?:and )?(?:(?:we|i|im|were)(?: am| are)? )?look(?:ing)? forward to (?:your (?:reply|response|answer)|hearing from you)(?: soon)?)?(?: |$))+"
)
WAITS_FOR_THEM = ("info", "offered", "in_discussion")   # here every word can be an answer, so staff read it


def is_thanks(text: str) -> bool:
    return bool(_THANKS.fullmatch(_plain(text)))


# A clear yes in other words. "Yes, but change the date" does not fit, so it is never sent by mistake
_CLEAR_YES = re.compile(
    r"(?:yes|yep|yeah|yup)(?: (?:it )?looks (?:good|correct|right))?(?: (?:thank you|thanks|please))?"
    r"|(?:(?:yes|yep|yeah|yup|ok|okay|sure) )?"
    r"(?:(?:it|its|that|thats|this|everything|all)(?: is)?(?: all)? (?:correct|right|good|fine|ok|okay)"
    r"|correct|i confirm|confirmed|confirm(?: it)?|(?:please )?send(?: it)?)(?: (?:thank you|thanks|please))?"
)


def _plain(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower().replace("'", "").replace("’", "")).strip()


def is_yes(text: str) -> bool:
    """"Yes, it is correct" is the same as YES. A question is not."""
    return "?" not in text and bool(_CLEAR_YES.fullmatch(_plain(text)))


def with_staff(organizer_id: str) -> bool:
    """They sent a request, and no other proposal is open. From here staff talk with them, and the bot is silent (D-76)."""
    return store.has_proposals(organizer_id) and not store.get_open_draft(organizer_id)


def save_for_staff(organizer_id: str, body: str, text: str) -> None:
    """Save it in the portal chat, with no reply. Only a thank you does not wait for staff, unless we asked them something (D-75)."""
    thanks = is_thanks(text) and "[file]" not in body and not any(
        r["status"] in WAITS_FOR_THEM for r in store.list_requests_for_organizer(organizer_id))
    store.save_message(organizer_id=organizer_id, sender="organizer", body=body, needs_reply=not thanks)


def _word(text: str) -> str:
    return text.strip().lower().rstrip(".!")


def _without_name(text: str, organizer: dict[str, Any]) -> str:
    """"YES" with only their own name below it is still YES."""
    first, _, below = text.strip().partition("\n")
    known = f"{organizer.get('contact_name') or ''} {organizer.get('org_name') or ''}".lower().split()
    return first if all(word.strip(".,") in known for word in below.lower().split()) else text


def _missing_contact(organizer: dict[str, Any]) -> list[str]:
    return [f for f in CONTACT_FIELDS if not (organizer.get(f) or "").strip()]


def _organizer(organizer_id: str) -> dict[str, Any]:
    return store.get_organizer_by_id(organizer_id) or {}


def _quiet(conversation: dict[str, Any]) -> bool:
    raw = conversation.get("quiet_until")
    if not raw:
        return False
    try:
        until = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return False
    return (until if until.tzinfo else until.replace(tzinfo=timezone.utc)) > datetime.now(timezone.utc)


def _show_summary(organizer_id: str, draft: dict[str, Any]) -> None:
    store.update_conversation(organizer_id, step="ch_confirm", remove_keys=("last_missing",))
    say(organizer_id, f"{draft_flow.format_summary(draft['fields'])}\n\n{messages.CHANNEL_CONFIRM}")


def next_step(organizer_id: str, draft: dict[str, Any], *, lead: str = "") -> None:
    """Ask for what is still missing, or show the summary."""
    missing_contact = _missing_contact(_organizer(organizer_id))
    if missing_contact:
        store.update_conversation(organizer_id, step="ch_contact")
        say(organizer_id, messages.CONTACT if len(missing_contact) == 3 else _still_missing_contact(missing_contact, None, None))
        return
    draft, missing, had_past_date = draft_flow.sync_draft_missing(draft)
    if missing:
        store.update_conversation(organizer_id, step="ch_details", data_updates={"last_missing": missing})
        text = draft_flow.format_initial_missing(missing, draft["fields"].get("packages") or [], had_past_date=had_past_date)
        say(organizer_id, f"{lead}\n\n{text}" if lead else text)
        return
    _show_summary(organizer_id, draft)


def start(organizer_id: str, file_row: dict[str, Any]) -> None:
    """Called after the AI read says the PDF is a proposal."""
    draft = store.get_draft_by_file(file_row["id"])
    if not draft:
        store.mark_proposal_file_failed(file_row["id"])
        say(organizer_id, messages.CANT_READ)
        return
    next_step(organizer_id, draft)


def _still_missing_contact(missing: list[str], phone_error: str | None, text_error: str | None) -> str:
    leads = [t for t in (text_error,) if t]
    if phone_error == "short":
        leads.append(messages.PHONE_TOO_SHORT)
    elif phone_error in ("long", "invalid"):
        leads.append(messages.PHONE_NOT_VALID)
    lead = "\n".join(leads) if leads else messages.THANK_YOU
    lines = [f"{i}. {CONTACT_PROMPTS[f]}" for i, f in enumerate(missing, start=1)]
    return f"{lead}\n\n{messages.STILL_MISSING}\n" + "\n".join(lines)


def _on_contact(organizer_id: str, text: str, draft: dict[str, Any] | None) -> None:
    missing = _missing_contact(_organizer(organizer_id))
    parsed = parse_answers.parse_contact(text, missing)
    if parsed.updates:
        store.update_organizer_contact(organizer_id, parsed.updates)
    still = _missing_contact(_organizer(organizer_id))
    if still:
        say(organizer_id, _still_missing_contact(still, parsed.phone_error, parsed.text_error))
        return
    if draft:
        next_step(organizer_id, draft)
    else:
        store.set_step(organizer_id, "menu")
        say(organizer_id, messages.THANK_YOU)


def _on_details(organizer_id: str, text: str, draft: dict[str, Any], conversation: dict[str, Any]) -> None:
    draft, current, _ = draft_flow.sync_draft_missing(draft)
    data = conversation.get("data") if isinstance(conversation.get("data"), dict) else {}
    expected = [k for k in data.get("last_missing") or [] if isinstance(k, str)] or current
    if not expected:
        _show_summary(organizer_id, draft)
        return
    fields = draft["fields"]
    packages = fields.get("packages") or []
    cities, event_types = store.get_active_lists()
    parsed = parse_answers.parse_draft_answers(text, expected, cities=cities, event_types=event_types, packages=packages,
                                               existing_support_note=str(fields.get("support_note") or ""))
    if parsed.saved_any:
        fields.update(parsed.field_updates)
        for idx, price in parsed.package_prices.items():
            if 0 <= idx < len(packages):
                packages[idx]["amount"] = price
        draft["fields"] = fields
    draft, still, _ = draft_flow.sync_draft_missing(draft)
    if still:
        store.update_conversation(organizer_id, step="ch_details", data_updates={"last_missing": still})
        say(organizer_id, draft_flow.format_still_missing(still, packages, errors=parsed.errors, saved_any=parsed.saved_any))
        return
    _show_summary(organizer_id, draft)


def _on_confirm(organizer_id: str, text: str, draft: dict[str, Any]) -> None:
    text = _without_name(text, _organizer(organizer_id))
    word = _word(text)
    if word in NO:
        store.drop_draft(draft["id"])
        store.set_step(organizer_id, "menu")
        say(organizer_id, messages.CHANNEL_CANCELLED)
        return
    if word not in YES and not is_yes(text):
        say(organizer_id, messages.CHANNEL_YES_OR_NO)
        return
    name = str(draft_flow.normalize_fields(draft.get("fields")).get("name") or "your event").strip()
    try:
        supabase.confirm_channel_draft(draft["id"], organizer_id)
    except supabase.RuleError as error:
        reason = str(error)
        if reason == "date_has_passed":
            fields = draft_flow.normalize_fields(draft.get("fields"))
            fields["event_date"] = None
            next_step(organizer_id, {**draft, "fields": fields}, lead=messages.WRONG_DATE)
        elif reason == "details_missing":
            next_step(organizer_id, draft)
        else:  # already sent or cancelled
            store.set_step(organizer_id, "menu")
        return
    store.set_step(organizer_id, "menu")
    say(organizer_id, messages.RECEIVED.format(event=name))


def handle_text(organizer_id: str, text: str, *, answer: str | None = None) -> None:
    """Every email with no PDF comes here. `text` is saved for staff, `answer` is the same without "Hello" and "Best regards"."""
    conversation = store.get_or_create_conversation(organizer_id)
    step = conversation.get("step") or "menu"
    draft = store.get_open_draft(organizer_id)
    text = text.strip()
    body = text[:4000] or "[message]"

    if step == "answer":
        store.save_message(organizer_id=organizer_id, sender="organizer", body=body, needs_reply=True)
        return
    if _quiet(conversation) or (step == "menu" and with_staff(organizer_id)):
        save_for_staff(organizer_id, body, text if answer is None else answer)
        return
    store.save_message(organizer_id=organizer_id, sender="organizer", body=body)
    text = text if answer is None else answer

    if step == "reading":
        say(organizer_id, messages.STILL_READING)
    elif step == "ch_contact":
        _on_contact(organizer_id, text, draft)
    elif step == "ch_details" and draft:
        _on_details(organizer_id, text, draft, conversation)
    elif step == "ch_confirm" and draft:
        _on_confirm(organizer_id, text, draft)
    elif draft:
        next_step(organizer_id, draft)
    else:
        max_per_day, _ = limits.get_limit_settings()
        say(organizer_id, messages.CHANNEL_SEND_PDF.format(max=max_per_day))
