"""After the AI read, tell a Messenger or email organizer what happened. Called by bot/after_read.py.

A proposal goes on to conversation.py: missing details, summary, then YES.
"""
from app.bot import messages
from app.channels.outbox import say
from app.services import limits


def notify(organizer_id: str, file_row: dict) -> None:
    state = file_row.get("state")
    if state == "failed":
        say(organizer_id, messages.CANT_READ)
    elif state == "not_proposal":
        ai = file_row.get("ai_result") if isinstance(file_row.get("ai_result"), dict) else {}
        one_event_problem = ai.get("is_proposal") is True and ai.get("is_single_event") is False
        say(organizer_id, messages.NOT_ONE_EVENT if one_event_problem else messages.NOT_PROPOSAL)
        if limits.wrong_files_limit_reached(organizer_id):
            say(organizer_id, messages.WRONG_FILES_STOP)
    elif state == "proposal":
        from app.channels import conversation

        conversation.start(organizer_id, file_row)
