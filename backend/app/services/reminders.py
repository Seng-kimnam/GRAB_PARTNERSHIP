"""Reminders for requests that wait too long, see docs/PRD.md. Each one once. Owner: FS1 and FS3

Closing is done by close_due() in the database. Telling the organizer about it is FS3's tell_event job.
"""
import logging
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.bot import reminders as bot_reminders
from app.config import settings
from app.services import supabase, telegram

log = logging.getLogger(__name__)
CAMBODIA = ZoneInfo("Asia/Phnom_Penh")
OFFER_REMINDER_BEFORE = timedelta(days=2)


def working_days(since: datetime, now: datetime) -> int:
    """Monday to Friday, Cambodia time. Public holidays are not counted out."""
    day, end, count = since.astimezone(CAMBODIA).date(), now.astimezone(CAMBODIA).date(), 0
    while day < end:
        day += timedelta(days=1)
        count += day.weekday() < 5
    return count


def _once(table: str, column: str, row_id, old: str | None, now: datetime, send: Callable[[], object]) -> None:
    """Saves the date first, then sends, so two runs at the same time never send the same reminder twice.

    If the reminder clearly was not sent, the date goes back and the next run tries again. After a timeout nobody knows
    if it arrived, so it is not sent again. One failing reminder never stops the others.
    """
    mark = now.isoformat()
    try:
        if not supabase.swap_reminded(table, column, row_id, old, mark):
            return
        try:
            send()
        except Exception as error:
            if not (isinstance(error, telegram.TelegramError) and error.error_code is None):
                supabase.swap_reminded(table, column, row_id, mark, old)
            raise
    except Exception as error:  # only the type: the text of an error can hold personal data
        log.warning("reminder for %s failed: %s", table, type(error).__name__)


def _staff(now: datetime) -> None:
    group = settings().telegram_staff_group_id
    if not group or not supabase.get_settings()["group_alerts"]:
        return  # not marked, so it is sent once the group is set up
    low = supabase.newest_rules()["low_score_below"]
    for r in supabase.requests_waiting():
        since = datetime.fromisoformat(r["status_at"])
        if r["staff_reminded_at"] and datetime.fromisoformat(r["staff_reminded_at"]) >= since:
            continue
        if r["status"] == "submitted" and r["score"] is not None and r["score"] < low:
            due, why = now - since >= timedelta(days=7), "has waited 7 days for review (low score)"
        else:
            what = "review" if r["status"] == "submitted" else "an answer to their reply"
            due, why = working_days(since, now) >= 3, f"has waited 3 working days for {what}"
        if due:
            text = f"Reminder: {r['code']} {r['name']} {why}."
            _once("requests", "staff_reminded_at", r["id"], r["staff_reminded_at"], now, lambda: telegram.send_message(group, text))


def _organizers(now: datetime) -> None:
    for q in supabase.questions_to_remind((now - timedelta(days=2)).isoformat()):
        r = supabase.get_request(q["request_id"])
        if r and r["status"] == "info":
            _once("info_requests", "reminded_at", q["id"], None, now, lambda: bot_reminders.remind_info(q["id"]))
    for o in supabase.offers_to_remind((now + OFFER_REMINDER_BEFORE).isoformat()):
        ends = datetime.fromisoformat(o["ends_at"])
        r = supabase.get_request(o["request_id"])
        if r and ends > now:
            _once("offers", "reminded_at", o["id"], None, now, lambda: bot_reminders.remind_offer(o["id"]))
    bot_reminders.tell_busy_due(now)


def run(now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    for part in (_staff, _organizers):
        try:
            part(now)
        except Exception as error:  # one failing reminder must not stop closing or the jobs
            log.warning("reminders failed: %s", type(error).__name__)
