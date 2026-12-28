"""Read new mail in the proposals mailbox and send each one through the same intake step."""
from datetime import datetime
import logging

from app.bot import messages, store
from app.channels import conversation, intake
from app.channels.outbox import say
from app.config import settings
from app.services import mailbox, supabase
from app.services.mailbox import MailError

log = logging.getLogger(__name__)


def _allowed(sender: str) -> bool:
    """EMAIL_ALLOWED_SENDERS, with commas between. Empty means everyone."""
    allowed = {address.strip().lower() for address in settings().email_allowed_senders.split(",")} - {""}
    return not allowed or sender.lower() in allowed


def handle(mail: mailbox.Mail) -> str:
    if not _allowed(mail.sender):
        log.warning("email skipped: the sender is not in EMAIL_ALLOWED_SENDERS")  # never log the address
        return "not_allowed"  # no reply and nothing saved. poll() marks it as read
    if not mail.sender or mail.automatic:
        return "skipped"   # never answer a robot, or we can loop
    if mail.not_trusted:
        return "not_trusted"  # the From address may be fake, so we don't answer it
    if not supabase.save_channel_update("email", mail.message_id):
        return "duplicate"
    organizer = supabase.channel_organizer("email", mail.sender)
    organizer_id = organizer["id"]
    # So our reply goes into the same mail thread. Gmail needs the same subject too
    store.update_conversation(organizer_id, data_updates={
        "email_reply_to": mail.message_id if mail.message_id.startswith("<") else None, "email_subject": mail.subject})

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
    if not mailbox.is_on():
        return 0
    try:
        mails = mailbox.fetch_new(since, sender, handled)
    except MailError as error:
        log.warning("email poll failed: %s", error)
        return 0
    done = []
    for uid, raw in mails:
        try:
            handle(mailbox.parse(raw))
        except Exception as error:  # one bad mail must not stop the others
            log.warning("email handle failed: %s", type(error).__name__)
        done.append(uid)
        if handled is not None:
            handled.add(uid)  # with a start time we do not look at unread, so we remember it here
    try:
        mailbox.mark_read(done)
    except MailError as error:
        log.warning("email mark failed: %s", error)
    return len(done)
