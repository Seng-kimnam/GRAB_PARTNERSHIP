"""The one intake step for Messenger and email. It does what bot/handlers.py does for a Telegram PDF."""
import hashlib
import logging
from uuid import uuid4

from app.bot import faq_flow, messages, store
from app.channels import conversation
from app.channels.outbox import say
from app.services import limits, storage

log = logging.getLogger(__name__)
MAX_FILE_BYTES = 20 * 1024 * 1024


def take_pdf(organizer_id: str, file_name: str, data: bytes) -> str:
    """Check the PDF, save it in R2, queue the AI read and reply. Returns what happened, for tests and logs."""
    store.save_message(organizer_id=organizer_id, sender="organizer", body="[file]")
    if len(data) > MAX_FILE_BYTES:
        say(organizer_id, messages.TOO_BIG)
        return "too_big"
    if not data.startswith(b"%PDF-"):
        say(organizer_id, messages.NOT_PDF)
        return "not_pdf"

    draft = store.get_open_draft(organizer_id)
    if draft:  # one proposal at a time. Our question goes along again, maybe they never saw it
        conversation.next_step(organizer_id, draft, lead=messages.CHANNEL_FINISH_FIRST)
        return "draft_open"

    sha256 = hashlib.sha256(data).hexdigest()
    same = store.request_with_same_pdf(organizer_id, sha256)
    if same:  # exactly this PDF is already with our team, so it is not read again
        say(organizer_id, faq_flow.already_sent(same, email=True))
        return "already_sent"

    limit = limits.check_upload_limit(organizer_id)
    if not limit.allowed:
        if limit.reason == "wrong_files":
            say(organizer_id, messages.WRONG_FILES_STOP)
        else:
            say(organizer_id, messages.DAILY_LIMIT.format(max=limit.max_proposals_per_day))
        return "limit"

    file_id = str(uuid4())
    # one PDF at a time, the same as Telegram
    if not store.try_set_reading_state(organizer_id, file_id):
        say(organizer_id, messages.CHANNEL_STILL_READING)
        return "still_reading"

    try:
        r2_key = storage.save_pdf(organizer_id, file_id, data)
        store.create_proposal_file(file_id=file_id, organizer_id=organizer_id, r2_key=r2_key,
                                   file_name=file_name[:200] or "proposal.pdf", num_bytes=len(data),
                                   sha256=sha256)
    except Exception as error:  # only the type: an error text can hold personal data
        log.warning("channel PDF save failed: %s", type(error).__name__)
        store.claim_reading_file(organizer_id, file_id)
        say(organizer_id, messages.CANT_READ)
        return "cant_save"

    over_limit, max_per_day = limits.proposal_over_daily_limit(organizer_id)
    if over_limit:
        store.mark_proposal_file_failed(file_id)
        store.claim_reading_file(organizer_id, file_id)
        say(organizer_id, messages.FILE_TOMORROW.format(max=max_per_day, file=file_name[:200] or "this file"))
        return "limit"

    try:
        store.queue_read_proposal_job(file_id)
    except Exception as error:
        log.warning("channel read job failed: %s", type(error).__name__)
        store.mark_proposal_file_failed(file_id)
        store.claim_reading_file(organizer_id, file_id)
        say(organizer_id, messages.CANT_READ)
        return "cant_queue"

    say(organizer_id, messages.READING)
    return "reading"
