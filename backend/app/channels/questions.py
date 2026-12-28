"""Answer a typed question on Messenger with a saved answer (D-68). Email never comes here.

The AI only picks a saved answer or a label, the same as on Telegram (bot/faq_flow.py). A question the bot can't answer
goes straight to staff in the portal chat, and is never lost.
"""
import re
from typing import Any

from app.ai import gateway
from app.bot import buttons, draft_flow, faq_flow, messages, parse_answers, store
from app.channels.conversation import is_yes
from app.channels.outbox import say
from app.services import limits

YES = {"yes", "y", "ok", "okay", "confirm", "/confirm", "confrim", "/confrim", "confirm it", "yes confirm", "send", "send it"}
NO = {"no", "n", "cancel", "stop"}

# People often leave out the "?" in Messenger
_QUESTION_START = re.compile(
    r"^(?:(?:hi|hello|hey|and|so|please|ok|okay)[\s,.!]+)*"
    r"(?:what|when|where|who|which|why|how|can|could|do|does|did|is|are|will|would|should|may)(?:'s|’s)?\s+\w",
    re.IGNORECASE,
)


def should_answer(text: str) -> bool:
    """The condition for the AI: the gateway is set up, and the message is a question in English."""
    if not gateway.ready() or parse_answers.has_khmer(text):
        return False
    return "?" in text or bool(_QUESTION_START.match(text.strip()))


def _has_meaning(text: str) -> bool:
    """A text that is not a question, but may still ask something: "I want to know how to apply" (D-70)."""
    return gateway.ready() and not parse_answers.has_khmer(text) and len(re.findall(r"[A-Za-z]{2,}", text)) >= 3


def _to_staff(organizer_id: str, message_id: int, question_id: int, *, lead: str = "") -> None:
    if store.claim_message_for_staff(message_id, organizer_id):
        store.mark_bot_question_sent(question_id, organizer_id)
    say(organizer_id, f"{lead}\n\n{messages.TEAM_WILL_REPLY}" if lead else messages.TEAM_WILL_REPLY, buttons.back_to_menu_keyboard())


def on_typed(organizer_id: str, text: str, message_id: int) -> None:
    """A text at the menu, already saved as `message_id`."""
    has_request = store.has_proposals(organizer_id)
    if should_answer(text):
        answer(organizer_id, text, message_id, has_request=has_request)
    elif has_request:
        # they already sent a request: what they write goes to staff in the portal chat
        store.claim_message_for_staff(message_id, organizer_id)
        say(organizer_id, messages.TEAM_WILL_REPLY, buttons.back_to_menu_keyboard())
    elif _has_meaning(text):
        answer(organizer_id, text, message_id, has_request=False, is_question=False)
    else:
        _send_menu(organizer_id)


def _send_menu(organizer_id: str) -> None:
    max_per_day, _ = limits.get_limit_settings()
    say(organizer_id, messages.CHANNEL_SEND_PDF.format(max=max_per_day), buttons.menu_keyboard(False))


def on_summary(organizer_id: str, text: str, draft: dict[str, Any], conversation: dict[str, Any], send_fn: Any) -> bool:
    """A text under the summary: YES is the same as Confirm, NO cancels, a question is answered. False: show the summary again."""
    word = text.strip().lower().rstrip(".!")
    if word in YES or is_yes(text):
        shown = (conversation.get("data") or {}).get("summary_message_id")
        draft_flow.handle_confirm_button(organizer_id, None, draft["id"], shown, conversation, send_fn)
        return True
    if word in NO:
        store.drop_draft(draft["id"])
        store.update_conversation(organizer_id, step="menu", remove_keys=draft_flow.DRAFT_DATA_KEYS)
        say(organizer_id, messages.CHANNEL_CANCELLED, buttons.back_to_menu_keyboard())
        return True
    if parse_answers.is_question(text) and should_answer(text) and not draft_flow.asks_to_change(text):
        faq_flow.handle_draft_question(organizer_id, None, text, send_fn)
    return False


def answer(organizer_id: str, text: str, message_id: int, *, has_request: bool, is_question: bool = True) -> None:
    """`message_id` is their saved message. With a request at Grab, only a saved answer comes from the bot. Staff get the rest.

    If the bot does not know, a question goes to staff. Any other text gets the menu, so staff do not get small talk.
    """
    def save(result: str, answer_ids: list[int] | None = None) -> int:
        return store.save_bot_question(organizer_id=organizer_id, question=text, result=result, answer_ids=answer_ids)["id"]

    if faq_flow.is_private_question(text):
        save("private")
        say(organizer_id, messages.CANT_SHARE, buttons.back_to_menu_keyboard())
        return
    if faq_flow.is_status_question(text):
        save("own_request")
        say(organizer_id, faq_flow.format_my_proposals(store.list_requests_for_organizer(organizer_id)),
            buttons.back_to_menu_keyboard())
        return
    if len(text) > faq_flow.MAX_QUESTION_LEN or store.questions_today(organizer_id) >= faq_flow.MAX_QUESTIONS_PER_DAY:
        if is_question:
            _to_staff(organizer_id, message_id, save("unknown"))
        else:
            _send_menu(organizer_id)
        return

    answers = store.list_bot_answers()
    label, answer_ids = faq_flow.pick_answer(text, answers)
    question_id = save(label, answer_ids)
    if label in ("answered", "partly"):
        by_id = {int(row["id"]): str(row["answer"]) for row in answers}
        reply = "\n\n".join(by_id[i] for i in answer_ids)
        if label == "answered":
            say(organizer_id, reply, buttons.after_faq_keyboard())
        else:
            _to_staff(organizer_id, message_id, question_id, lead=reply)
    elif not has_request and label in faq_flow.LABEL_REPLIES:
        say(organizer_id, faq_flow.LABEL_REPLIES[label], buttons.back_to_menu_keyboard())
    elif not has_request and label == "offer":
        say(organizer_id, messages.TYPED_OFFER_NO_REQUEST, buttons.send_proposal_keyboard())
    elif is_question:
        _to_staff(organizer_id, message_id, question_id)
    else:
        _send_menu(organizer_id)
