"""Send a text to a Messenger or email organizer. Save first, then send (rule 6)."""
import logging

from app.bot import buttons, messages, store
from app.services import mailbox, messenger, supabase
from app.services.mailbox import MailError
from app.services.messenger import MessengerError

log = logging.getLogger(__name__)
Keyboard = list[list[dict[str, str]]]

# These buttons must stay in the chat, also when a newer message comes: the answer can come days later. The rest can go away.
# Meta sends a tap on them only if the page is subscribed to messaging_postbacks. Any text under the summary or a counter
# shows it again with new buttons, so Confirm and Edit do not need to stay, and work without that setting (D-73)
STAY = (buttons.OFFER_ACCEPT_PREFIX, buttons.OFFER_COUNTER_PREFIX, buttons.INFO_ANSWER_PREFIX, buttons.STILL_INTERESTED_PREFIX)


class ChannelError(Exception):
    """temporary: the same message can work a few minutes later."""

    def __init__(self, text: str, *, temporary: bool = False):
        super().__init__(text)
        self.temporary = temporary


def deliver(organizer: dict, text: str, reply_markup: Keyboard | None = None, message_id: int = 0, *, is_offer: bool = False) -> str:
    """Send a text that is already saved. Returns the channel's message id. Raises ChannelError.

    Messenger gets the same buttons as Telegram. Email gets only the text.
    """
    try:
        if organizer["channel"] == "messenger":
            if reply_markup:
                stay = any(b["callback_data"].startswith(STAY) for row in reply_markup for b in row)
                return messenger.send_buttons(organizer["fb_psid"], text, reply_markup, message_id, stay=stay)
            return messenger.send_text(organizer["fb_psid"], text)
        if organizer["channel"] == "email":
            text = f"{text}\n\n{messages.CHANNEL_OFFER_HINT}" if is_offer else text
            data = store.get_or_create_conversation(organizer["id"]).get("data") or {}
            return mailbox.send(organizer["email"], data.get("email_subject") or messages.EMAIL_SUBJECT, text, in_reply_to=data.get("email_reply_to"))
    except (MessengerError, MailError) as error:
        raise ChannelError(str(error), temporary=getattr(error, "temporary", False)) from None
    raise ChannelError("not a Messenger or email organizer")


def say(organizer_id: str, text: str, reply_markup: Keyboard | None = None) -> bool:
    """Save the bot message, send it, then mark it sent or failed."""
    saved = store.save_message(organizer_id=organizer_id, sender="bot", body=text, delivery="waiting")
    return send_saved(organizer_id, saved["id"], text, reply_markup) is not None


def send_saved(organizer_id: str, message_id: int, text: str, reply_markup: Keyboard | None = None, *,
               is_offer: bool = False) -> int | None:
    """Send a bot message that is already saved. Returns its id in our database, or None if it did not go out.

    After a temporary problem an email stays "waiting", and the send_message job sends it a few minutes later.
    """
    organizer = supabase.organizer_address(organizer_id)
    try:
        if not organizer:
            raise ChannelError("organizer not found")
        deliver(organizer, text, reply_markup, message_id, is_offer=is_offer)
    except ChannelError as error:
        log.warning("channel send failed: %s", error)
        if error.temporary:
            return None
        store.mark_message_delivery(message_id, "failed")
        return None
    store.mark_message_delivery(message_id, "sent")
    return message_id
