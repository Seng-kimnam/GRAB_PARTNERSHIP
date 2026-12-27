"""Called every minute by pg_cron. Owner: FS1"""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Header, HTTPException

from app.config import settings
from app.security import same_secret
from app.services import jobs, reminders, supabase

log = logging.getLogger(__name__)
router = APIRouter(prefix="/internal", tags=["internal"])


def _safely(step) -> None:
    """A problem in one step must not stop the jobs. The next minute tries again."""
    try:
        step()
    except Exception as error:  # only the type: the text of an error can hold personal data
        log.warning("%s failed: %s", step.__name__, type(error).__name__)


@router.post("/run-jobs")
def run_jobs(x_cron_secret: str = Header(default="")) -> dict:
    if not same_secret(x_cron_secret, settings().cron_secret):
        raise HTTPException(403)
    _safely(supabase.close_due)
    _safely(reminders.run)
    now = datetime.now(ZoneInfo("Asia/Phnom_Penh"))
    if (now.hour, now.minute) == (3, 0):  # once a day
        _safely(supabase.clean_old)
    return {"ok": True, "jobs": jobs.run()}
