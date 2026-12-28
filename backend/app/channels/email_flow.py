"""Read new mail in the proposals mailbox and send each one through the same intake step."""
from datetime import datetime, timedelta, timezone
import logging

from app.bot import messages, store
from app.channels import conversation, intake
from app.channels.outbox import say
from app.services import limits, mailbox, supabase
from app.services.mailbox import MailError

log = logging.getLogger(__name__)
MAX_TRIES = 3
MAX_REPLIES_A_DAY = 30   # LIMIT for one address. A robot that does not say it is one would answer us for ever

# The live poll also looks at opened mail, so it remembers what it did. After a restart, channel_updates stops a second answer
_handled: set[bytes] = set()
_failed: dict[str, int] = {}  # Message-ID -> how often it broke


def _allowed(sender: str) -> bool:
    allowed = mailbox.allowed_senders()
    return not allowed or sender.lower() in allowed


def max_replies() -> int:
    """One proposal needs about 4 mails from us, so more proposals a day in Settings need more replies."""
    return max(MAX_REPLIES_A_DAY, 4 * limits.get_limit_settings()[0])


def handle(mail: mailbox.Mail, again: bool = False) -> str:
    """again: this mail broke before, so it is in channel_updates already."""
    if not _allowed(mail.sender):
        log.warning("email skipped: the sender is not in EMAIL_ALLOWED_SENDERS")  # never log the address
        return "not_allowed"  # no reply and nothing saved. poll() marks it as read
    if not mail.sender or mail.automatic:
        return "skipped"   # never answer a robot, or we can loop
    if mail.not_trusted:
        return "not_trusted"  # the From address may be fake, so we don't answer it
    if not supabase.save_channel_update("email", mail.message_id) and not again:
        return "duplicate"
    organizer = supabase.channel_organizer("email", mail.sender)
    organizer_id = organizer["id"]
    # So our reply goes into the same mail thread. Gmail needs the same subject too
    store.update_conversation(organizer_id, data_updates={
        "email_reply_to": mail.message_id if mail.message_id.startswith("<") else None, "email_subject": mail.subject})

    day_ago = datetime.now(timezone.utc) - timedelta(days=1)
    if store.count_bot_messages_since(organizer_id, day_ago.isoformat()) >= max_replies():
        body = f"{mail.text}\n\n[file]" if mail.pdfs or mail.other_files or mail.too_big else mail.text
        conversation.save_for_staff(organizer_id, body.strip() or "[message]", mail.text)  # nothing is lost, but the bot is silent
        return "too_many"

    if mail.too_big and not mail.pdfs:
        store.save_message(organizer_id=organizer_id, sender="organizer", body="[file]")
        say(organizer_id, messages.TOO_BIG)
        return "too_big"
    if not mail.pdfs:
        answering = (mail.text and store.get_open_draft(organizer_id)) or conversation.with_staff(organizer_id)
        if mail.other_files and not answering:
            store.save_message(organizer_id=organizer_id, sender="organizer", body="[file]")
            say(organizer_id, messages.NOT_PDF)
            return "not_pdf"
        text = mail.text
        if not text and not mail.subject.lower().startswith("re:"):  # an empty mail, with the words in the subject
            text = mail.subject
        conversation.handle_text(organizer_id, f"{text}\n\n[file]" if mail.other_files else text, answer=mailbox.answer_only(text))
        return "text"
    file_name, data = mail.pdfs[0]
    result = intake.take_pdf(organizer_id, file_name, data)
    if len(mail.pdfs) > 1:
        say(organizer_id, messages.CHANNEL_STILL_READING)
    return result


def poll(since: datetime | None = None, sender: str | None = None, handled: set[bytes] | None = None) -> int:
    """Called every 30 seconds. Returns how many mails it handled. since, sender and handled are for a test: see mailbox.fetch_new."""
    handled = _handled if handled is None else handled
    if not mailbox.is_on():
        return 0
    try:
        mails = mailbox.fetch_new(since, sender, handled)
    except MailError as error:
        log.warning("email poll failed: %s", error)
        return 0
    done = []
    for uid, raw in mails:
        message_id = ""
        try:
            mail = mailbox.parse(raw)
            message_id = mail.message_id
            result = handle(mail, again=message_id in _failed)
            if result != "not_allowed":  # that one has its own line
                log.warning("email: %s", result)  # so we can see why a mail got no answer
            _failed.pop(message_id, None)
        except Exception as error:  # one bad mail must not stop the others
            log.warning("email handle failed: %s", type(error).__name__)
            tries = _failed.pop(message_id, 0) + 1
            if message_id and tries < MAX_TRIES:  # for example the database was away. The next poll tries again
                _failed[message_id] = tries
                continue
        done.append(uid)
        handled.add(uid)
    try:
        mailbox.mark_read(done)
    except MailError as error:
        log.warning("email mark failed: %s", error)
    return len(done)
