"""Runs the waiting jobs in processing_jobs. 3 tries, then "failed". Owner: FS1

Only kinds listed in HANDLERS are taken. A kind without a handler stays waiting.
advice and fact_check never raise for a failed AI call: they already try 3 times, and None means "nothing to show".
"""
import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.ai import advice, fact_check, read_proposal
from app.bot import after_read, buttons, group_alert, tell_event
from app.models.proposal import ProposalRead, ScoreFacts
from app.services import scoring, supabase, telegram

log = logging.getLogger(__name__)
CAMBODIA = ZoneInfo("Asia/Phnom_Penh")
MAX_TRIES = 3
PER_RUN = 10
STUCK_AFTER = timedelta(minutes=10)
BOT_SENDS_FIRST = timedelta(minutes=2)  # longer than the slowest send with its retries


class NotYet(Exception):
    """Not an error: run this job later."""

    def __init__(self, when: datetime):
        super().__init__()
        self.when = when


def score_request(data: dict) -> None:
    request = supabase.get_request(data["request_id"])
    if not request:
        return
    if request["score"] is None:
        read = ProposalRead.model_validate(supabase.get_file(request["file_id"])["ai_result"])
        rules = supabase.newest_rules()
        points = scoring.points(read.score_facts)
        sent = datetime.fromisoformat(request["submitted_at"]).astimezone(CAMBODIA).date()
        checks = scoring.rule_checks(
            sent=sent, event_date=date.fromisoformat(request["event_date"]), city=request["city"],
            event_type=request["event_type"], **{k: rules[k] for k in ("min_weeks", "cities", "event_types")})
        supabase.save_score(request["id"], {"score": scoring.score(points, rules), "score_parts": scoring.weighted(points, rules),
                                            "rule_checks": checks, "rules_version": rules["version"]})
    # separate jobs, so the alert goes out even if the advice or the online check fails. Nothing waits for them
    for kind in ("advice", "group_alert"):
        supabase.add_job(kind, f"{kind}:{request['id']}", {"request_id": request["id"]})
    try:
        supabase.add_job("fact_check", f"fact_check:{request['id']}", {"request_id": request["id"]})
    except Exception as error:   # 003_fact_check.sql is not run yet. The score, the advice and the alert still work
        log.warning("fact_check job not added: %s", type(error).__name__)


WEIGHTS = ("audience_fit", "mobility_demand", "measurable_value", "brand_visibility")


def run_advice(data: dict) -> None:
    """Jev's suggestion for staff. Advice that is already saved is never asked for again."""
    request = supabase.get_request(data["request_id"])
    if not request or request["advice"] or request["score"] is None:
        return
    result = (supabase.get_file(request["file_id"]) or {}).get("ai_result")
    facts = ProposalRead.model_validate(result).score_facts if result else ScoreFacts()
    rules = supabase.rules_version(request["rules_version"]) or supabase.newest_rules()
    advice.run_advice(request=request, packages=supabase.request_packages(request["id"]),
                      facts=facts, weights={k: rules[k] for k in WEIGHTS},
                      budget_left=float(supabase.budget_left()),
                      save=lambda value: supabase.save_advice(request["id"], value))


def run_fact_check(data: dict) -> None:
    """The online check. Only information for staff, so a failed check saves nothing and is not tried again."""
    request = supabase.get_request(data["request_id"])
    if not request or request.get("fact_check"):
        return
    fact_check.run_fact_check(request=request, save=lambda value: supabase.save_fact_check(request["id"], value))


def send_message(data: dict) -> None:
    message = supabase.get_message(data["message_id"])
    if not message:
        return
    if message["delivery"] == "waiting":
        # The bot sends its own replies right after saving them. Only step in if it clearly did not.
        if message["sender"] == "bot":
            when = datetime.fromisoformat(message["created_at"]) + BOT_SENDS_FIRST
            if when > datetime.now(timezone.utc):
                raise NotYet(when)
        chat_id = supabase.chat_id_of(message["organizer_id"])
        if chat_id is None:  # a Messenger or email organizer (D-66)
            from app.channels import outbox

            organizer = supabase.organizer_address(message["organizer_id"])
            if not organizer:
                return
            offer = message["sender"] == "bot" and message["offer_id"]
            outbox.deliver(organizer, message["body"], buttons.offer_keyboard(message["offer_id"]) if offer else None, message["id"],
                           is_offer=bool(offer))
            supabase.set_delivery(message["id"], "sent")
        else:
            if message["sender"] == "bot" and message["offer_id"]:
                tg_id = telegram.send_buttons(chat_id, message["body"], buttons.offer_keyboard(message["offer_id"]))
            else:
                tg_id = telegram.send_message(chat_id, message["body"])
            supabase.set_delivery(message["id"], "sent", tg_id)
    elif message["delivery"] != "sent":
        return
    # Also on a second try after the send worked. The database sets the date only once.
    if message["offer_id"]:
        supabase.offer_delivered(message["offer_id"])


HANDLERS = {
    "score_request": score_request,
    "send_message": send_message,
    "tell_event": lambda data: tell_event.tell_event(data["event_id"]),
    "group_alert": lambda data: group_alert.group_alert(data["request_id"]),
    "read_proposal": lambda data: read_proposal.read_proposal(data["file_id"]),
    "advice": run_advice,
    "fact_check": run_fact_check,
}


def _gave_up(job: dict) -> None:
    if job["kind"] == "send_message":
        message = supabase.get_message(job["input"]["message_id"])
        if message and message["delivery"] == "waiting":  # never call a sent message failed
            supabase.set_delivery(message["id"], "failed")
    elif job["kind"] == "read_proposal":
        try:
            after_read.fail_and_notify(job["input"]["file_id"])
        except Exception as error:
            log.warning("after_read on gave_up failed: %s", type(error).__name__)


def _failed(job: dict, tries: int, error: str) -> None:
    if tries < MAX_TRIES:
        later = datetime.now(timezone.utc) + timedelta(minutes=tries)
        supabase.retry_job(job["id"], error, later.isoformat())
    else:
        supabase.fail_job(job["id"], error)
        _gave_up(job)


def run() -> int:
    """Returns how many jobs were done."""
    for job in supabase.stuck_jobs((datetime.now(timezone.utc) - STUCK_AFTER).isoformat()):
        if supabase.claim_stuck(job):
            _failed(job, job["tries"], "stopped in the middle")
    done = 0
    for job in supabase.due_jobs(list(HANDLERS), PER_RUN):
        if not supabase.claim_job(job):
            continue
        try:
            HANDLERS[job["kind"]](job["input"])
        except NotYet as later:
            supabase.postpone_job(job["id"], job["tries"], later.when.isoformat())
        except Exception as error:
            # only the type: the text of an error can hold personal data or a key
            log.warning("job %s (%s) failed: %s", job["id"], job["kind"], type(error).__name__)
            _failed(job, job["tries"] + 1, type(error).__name__)
        else:
            supabase.finish_job(job["id"])
            done += 1
    return done
