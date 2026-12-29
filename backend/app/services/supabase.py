"""The only file that talks to the database. Other files call these functions."""
import base64
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from threading import Lock

import httpx
from postgrest.exceptions import APIError
from supabase import Client, ClientOptions, create_client

from app.config import settings

_POOL_LIMITS = httpx.Limits(max_connections=20, max_keepalive_connections=10)
_QUERY_POOL = ThreadPoolExecutor(max_workers=8)
_AUTH_CACHE_TTL = 60.0
_AUTH_CACHE_MAX = 500
_auth_cache: dict[str, tuple[str, float]] = {}
_auth_lock = Lock()


class RuleError(Exception):
    """A business rule said no, for example over_budget or already_changed."""


RULES = {"not_found", "already_changed", "no_access", "details_missing", "date_has_passed", "choose_a_package", "no_packages",
         "over_budget", "use_approve", "no_last_offer", "offer_not_complete", "offer_closed", "no_counter", "counter_not_complete",
         "reason_missing", "request_is_confirmed", "move_not_allowed"}


@lru_cache
def db() -> Client:
    # HTTP/1.1, not the library's HTTP/2 (D-80). With HTTP/2 all threads share one connection. When Supabase closes it,
    # every write on it fails, and the library tries only reads again
    web = httpx.Client(http2=False, timeout=30, follow_redirects=True, limits=_POOL_LIMITS)
    return create_client(settings().supabase_url, settings().supabase_secret_key, ClientOptions(httpx_client=web))


@lru_cache
def _auth_client() -> httpx.Client:
    return httpx.Client(http2=False, timeout=10, limits=_POOL_LIMITS)


def run_parallel(*calls):
    """Run independent read-only DB calls concurrently on the shared HTTP/1.1 connection pool."""
    if len(calls) <= 1:
        return [fn() for fn in calls]
    futures = [_QUERY_POOL.submit(fn) for fn in calls]
    return [f.result() for f in futures]


def _jwt_exp(token: str) -> float | None:
    """Read the unverified exp claim only to cap cache lifetime; Supabase Auth still verifies the signature."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        exp = json.loads(base64.urlsafe_b64decode(padded)).get("exp")
        return float(exp) if isinstance(exp, (int, float)) else None
    except Exception:
        return None


def clear_auth_cache() -> None:
    with _auth_lock:
        _auth_cache.clear()


def _rpc(name: str, args: dict):
    try:
        return db().rpc(name, args).execute().data
    except Exception as err:
        message = getattr(err, "message", "")
        if message in RULES:
            raise RuleError(message) from err
        raise


def user_id_from_token(token: str) -> str | None:
    """Ask Supabase Auth whether the sign-in is still valid. Reuses the HTTP pool and caches valid tokens briefly."""
    now = time.time()
    with _auth_lock:
        cached = _auth_cache.get(token)
        if cached and cached[1] > now:
            return cached[0]
        if cached:
            _auth_cache.pop(token, None)

    r = _auth_client().get(
        f"{settings().supabase_url}/auth/v1/user",
        headers={"apikey": settings().supabase_secret_key, "Authorization": f"Bearer {token}"},
    )
    user_id = r.json().get("id") if r.status_code == 200 else None
    if user_id:
        exp = _jwt_exp(token)
        until = min(now + _AUTH_CACHE_TTL, exp) if exp is not None else now + _AUTH_CACHE_TTL
        if until > now:
            with _auth_lock:
                if len(_auth_cache) >= _AUTH_CACHE_MAX:
                    _auth_cache.clear()
                _auth_cache[token] = (user_id, until)
    return user_id


def get_staff(user_id: str) -> dict | None:
    rows = db().table("staff").select("user_id,display_name,role,disabled_at").eq("user_id", user_id).execute().data
    return rows[0] if rows else None


def save_update(update_id: int) -> bool:
    """False means Telegram sent this update before."""
    row = {"update_id": update_id}
    return bool(db().table("telegram_updates").upsert(row, on_conflict="update_id", ignore_duplicates=True).execute().data)


# Each step of the flow is one database function. It saves everything together, or nothing.
# Staff steps need p_staff. Organizer steps need the Telegram chat, so nobody can answer for another person.

def confirm_draft(draft_id: str, chat_id: int) -> str:
    return _rpc("confirm_draft", {"p_draft": draft_id, "p_chat": chat_id})


def approve(request_id: str, staff_id: str, package_id: int | None):
    return _rpc("approve_request", {"p_request": request_id, "p_staff": staff_id, "p_package": package_id})


def approve_counter(request_id: str, staff_id: str, offer_id: str):
    return _rpc("approve_counter", {"p_request": request_id, "p_staff": staff_id, "p_offer": offer_id})


def send_offer(request_id: str, staff_id: str, amount: int | None, includes: str | None, keep: bool = False):
    return _rpc("send_offer", {"p_request": request_id, "p_staff": staff_id, "p_amount": amount, "p_includes": includes, "p_keep": keep})


def ask_info(request_id: str, staff_id: str, question: str):
    return _rpc("ask_info", {"p_request": request_id, "p_staff": staff_id, "p_question": question})


def decline(request_id: str, staff_id: str, reason: str) -> None:
    _rpc("decline_request", {"p_request": request_id, "p_staff": staff_id, "p_reason": reason})


def offer_delivered(offer_id: str) -> str:
    """Call this when Telegram confirms the message. The 7 days start again from now."""
    return _rpc("offer_delivered", {"p_offer": offer_id})


# Who taps: `who` is the Telegram chat id (a number), or the organizer id of a Messenger organizer (D-69).
# The database checks that the offer or the request belongs to them.

def tapper(chat_id: int | None, organizer_id: str) -> int | str:
    return organizer_id if chat_id is None else chat_id


def _tapped_by(who: int | str) -> dict:
    return {"p_chat": None, "p_organizer": who} if isinstance(who, str) else {"p_chat": who}


def accept_offer(offer_id: str, who: int | str):
    return _rpc("accept_offer", {"p_offer": offer_id, **_tapped_by(who)})


def decline_offer(offer_id: str, who: int | str) -> None:
    _rpc("decline_offer", {"p_offer": offer_id, **_tapped_by(who)})


def counter_offer(offer_id: str, who: int | str, amount: int, includes: str) -> None:
    _rpc("counter_offer", {"p_offer": offer_id, **_tapped_by(who), "p_amount": amount, "p_includes": includes})


def answer_info(info_id: int, who: int | str, text: str) -> None:
    _rpc("answer_info", {"p_info": info_id, **_tapped_by(who), "p_text": text})


def still_interested(request_id: str, who: int | str) -> None:
    _rpc("still_interested", {"p_request": request_id, **_tapped_by(who)})


def files_today(organizer_id: str) -> dict:
    """{"proposals": 1, "wrong": 0}, counted by the day in Cambodia."""
    data = _rpc("files_today", {"p_organizer": organizer_id})
    return data[0] if isinstance(data, list) else data


def close_due() -> int:
    """Ends old offers, and closes unanswered or past requests. Safe to call every minute."""
    return _rpc("close_due", {})


def clean_old() -> int:
    """Deletes Telegram updates and finished jobs older than 30 days. Once a day is enough."""
    return _rpc("clean_old", {})


# Admin pages. updated_by makes the database write the change into admin_log.

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def add_rules_version(values: dict, staff_id: str) -> int:
    newest = db().table("rules_versions").select("low_score_below").order("version", desc=True).limit(1).execute().data[0]
    row = {**values, "low_score_below": newest["low_score_below"], "created_by": staff_id}
    return db().table("rules_versions").insert(row).execute().data[0]["version"]


def update_settings(values: dict, staff_id: str) -> None:
    db().table("settings").update({**values, "updated_by": staff_id, "updated_at": _now()}).eq("id", 1).execute()


def bot_answers() -> list[dict]:
    fields = "id,question,answer,other_words,show_as_button,position,updated_at"
    return db().table("bot_answers").select(fields).is_("removed_at", "null").order("position").order("id").execute().data


def _unique_question(query) -> list[dict]:
    try:
        return query.execute().data
    except APIError as err:
        if err.code == "23505":  # the same question is already there
            raise RuleError("already_exists") from err
        raise


def add_bot_answer(values: dict, staff_id: str) -> int:
    return _unique_question(db().table("bot_answers").insert({**values, "updated_by": staff_id}))[0]["id"]


def update_bot_answer(answer_id: int, values: dict, staff_id: str) -> bool:
    row = {**values, "updated_by": staff_id, "updated_at": _now()}
    return bool(_unique_question(db().table("bot_answers").update(row).eq("id", answer_id).is_("removed_at", "null")))


def remove_bot_answer(answer_id: int, staff_id: str) -> bool:
    """Hidden, not deleted."""
    row = {"removed_at": _now(), "updated_by": staff_id, "updated_at": _now()}
    return bool(db().table("bot_answers").update(row).eq("id", answer_id).is_("removed_at", "null").execute().data)


def open_bot_questions() -> list[dict]:
    """Questions the bot could not fully answer. No organizer details."""
    return (db().table("bot_questions").select("id,question,result,created_at").in_("result", ["unknown", "partly"])
            .is_("done_at", "null").order("created_at", desc=True).limit(100).execute().data)


def staff_list() -> list[dict]:
    fields = "user_id,email,display_name,role,joined_at,disabled_at"
    return db().table("staff").select(fields).order("display_name").execute().data


def update_staff(user_id: str, role: str | None, disabled: bool | None, staff_id: str) -> bool:
    row: dict = {"updated_by": staff_id}
    if role is not None:
        row["role"] = role
    if disabled is not None:
        row["disabled_at"] = _now() if disabled else None
    return bool(db().table("staff").update(row).eq("user_id", user_id).execute().data)


# Jobs. A job is taken only by an update that still sees it "waiting", so two runs never share one.

def due_jobs(kinds: list[str], limit: int) -> list[dict]:
    return (db().table("processing_jobs").select("id,kind,input,tries").eq("state", "waiting").in_("kind", kinds)
            .lte("run_after", _now()).order("id").limit(limit).execute().data)


def claim_job(job: dict) -> bool:
    row = {"state": "running", "started_at": _now(), "tries": job["tries"] + 1}
    return bool(db().table("processing_jobs").update(row).eq("id", job["id"]).eq("state", "waiting").execute().data)


def postpone_job(job_id: int, tries: int, run_after: str) -> None:
    """Back to waiting without counting a try."""
    db().table("processing_jobs").update({"state": "waiting", "tries": tries, "run_after": run_after}).eq("id", job_id).execute()


def finish_job(job_id: int) -> None:
    db().table("processing_jobs").update({"state": "done", "error": None}).eq("id", job_id).execute()


def retry_job(job_id: int, error: str, run_after: str) -> None:
    db().table("processing_jobs").update({"state": "waiting", "error": error, "run_after": run_after}).eq("id", job_id).execute()


def fail_job(job_id: int, error: str) -> None:
    db().table("processing_jobs").update({"state": "failed", "error": error}).eq("id", job_id).execute()


def stuck_jobs(started_before: str) -> list[dict]:
    return (db().table("processing_jobs").select("id,kind,input,tries,started_at").eq("state", "running")
            .lt("started_at", started_before).execute().data)


def claim_stuck(job: dict) -> bool:
    """Only one of two runs at the same time gets a stuck job."""
    return bool(db().table("processing_jobs").update({"started_at": _now()}).eq("id", job["id"]).eq("state", "running")
                .eq("started_at", job["started_at"]).execute().data)


def add_job(kind: str, unique_key: str, data: dict) -> None:
    """The same key twice adds nothing."""
    row = {"kind": kind, "unique_key": unique_key, "input": data}
    db().table("processing_jobs").upsert(row, on_conflict="unique_key", ignore_duplicates=True).execute()


def get_request(request_id: str) -> dict | None:
    rows = db().table("requests").select("*").eq("id", request_id).limit(1).execute().data
    return rows[0] if rows else None


def get_file(file_id: str) -> dict | None:
    rows = db().table("proposal_files").select("id,r2_key,file_name,ai_result,sha256").eq("id", file_id).limit(1).execute().data
    return rows[0] if rows else None


def requests_with_same_pdf(request_id: str, file_id: str, sha256: str | None = None) -> list[dict]:
    """Other requests made from exactly the same PDF, from any organizer. Only for staff (D-74)."""
    if sha256 is None:
        mine = db().table("proposal_files").select("sha256").eq("id", file_id).limit(1).execute().data
        sha256 = mine[0].get("sha256") if mine else None
    if not sha256:
        return []
    files = db().table("proposal_files").select("id").eq("sha256", sha256).execute().data
    rows = rows_in("requests", "id,code", "file_id", [f["id"] for f in files])
    return sorted(({"id": r["id"], "code": r["code"]} for r in rows if r["id"] != request_id), key=lambda r: r["code"])


def newest_rules() -> dict:
    return db().table("rules_versions").select("*").order("version", desc=True).limit(1).execute().data[0]


def save_score(request_id: str, values: dict) -> None:
    db().table("requests").update(values).eq("id", request_id).execute()


def get_message(message_id: int) -> dict | None:
    rows = db().table("messages").select("id,organizer_id,offer_id,sender,body,delivery,created_at").eq("id", message_id).limit(1).execute().data
    return rows[0] if rows else None


def chat_id_of(organizer_id: str) -> int | None:
    rows = db().table("organizers").select("tg_chat_id").eq("id", organizer_id).limit(1).execute().data
    return rows[0]["tg_chat_id"] if rows else None


def set_delivery(message_id: int, delivery: str, tg_message_id: int | None = None) -> None:
    row: dict = {"delivery": delivery}
    if tg_message_id is not None:
        row["tg_message_id"] = tg_message_id
    db().table("messages").update(row).eq("id", message_id).execute()


# Reading for the portal.

def all_requests() -> list[dict]:
    return db().table("requests").select("*").order("submitted_at", desc=True).limit(500).execute().data


def rows_in(table: str, fields: str, column: str, values: list) -> list[dict]:
    """Rows whose column is one of the values. Table and column names come from our code, never from a user."""
    if not values:
        return []
    return db().table(table).select(fields).in_(column, values).execute().data


def rules_version(version: int) -> dict | None:
    rows = db().table("rules_versions").select("*").eq("version", version).limit(1).execute().data
    return rows[0] if rows else None


def budget_left() -> float:
    return _rpc("budget_left", {})


# Chat.

def conversations() -> list[dict]:
    return db().table("conversations").select("organizer_id,archived_at").limit(500).execute().data


def recent_messages(organizer_id: str | None = None) -> list[dict]:
    query = db().table("messages").select("*")
    if organizer_id:
        query = query.eq("organizer_id", organizer_id)
    return query.order("id", desc=True).limit(1000).execute().data


def get_settings() -> dict:
    return db().table("settings").select("*").eq("id", 1).limit(1).execute().data[0]


def add_staff_message(organizer_id: str, staff_id: str, body: str, reply_to: int | None, request_id: str | None) -> int:
    """Saved as "waiting", so the database adds the send job by itself."""
    row = {"organizer_id": organizer_id, "sender": "staff", "staff_id": staff_id, "body": body, "delivery": "waiting",
           "reply_to": reply_to, "request_id": request_id}
    return db().table("messages").insert(row).execute().data[0]["id"]


def mark_answered(message_id: int, organizer_id: str, staff_id: str) -> None:
    """One reply answers this message and the plain chat messages before it. An older offer still waits for a decision."""
    row = {"needs_reply": False, "handled_at": _now(), "handled_by": staff_id}
    db().table("messages").update(row).eq("id", message_id).execute()
    (db().table("messages").update(row).eq("organizer_id", organizer_id).eq("needs_reply", True).eq("kind", "message")
     .lt("id", message_id).execute())


def set_quiet_until(organizer_id: str, until: str) -> None:
    db().table("conversations").update({"quiet_until": until}).eq("organizer_id", organizer_id).execute()


# Budget page.

def approved_since(start: str) -> list[dict]:
    return db().table("requests").select("agreed_amount").eq("status", "approved").gte("approved_at", start).execute().data


def open_offers() -> list[dict]:
    return db().table("offers").select("amount").eq("status", "open").execute().data


# Reminders. Each reminded_at column makes sure a reminder is sent once.

def requests_waiting() -> list[dict]:
    fields = "id,code,name,organizer_id,status,status_at,submitted_at,score,staff_reminded_at"
    return db().table("requests").select(fields).in_("status", ["submitted", "in_discussion"]).execute().data


def questions_to_remind(asked_before: str) -> list[dict]:
    return (db().table("info_requests").select("id,request_id").is_("answered_at", "null").is_("reminded_at", "null")
            .lt("asked_at", asked_before).execute().data)


def offers_to_remind(ends_before: str) -> list[dict]:
    """Open offers that were delivered, end soon and have no reminder yet."""
    rows = (db().table("offers").select("id,request_id,amount,ends_at,delivered_at").eq("status", "open")
            .is_("reminded_at", "null").lt("ends_at", ends_before).execute().data)
    return [r for r in rows if r["delivered_at"]]


def swap_reminded(table: str, column: str, row_id, old: str | None, new: str | None) -> bool:
    """Changes the date only if it is still `old`. False: another run was first."""
    update = db().table(table).update({column: new}).eq("id", row_id)
    return bool((update.is_(column, "null") if old is None else update.eq(column, old)).execute().data)


def add_bot_message(organizer_id: str, request_id: str, body: str) -> None:
    """Saved as "waiting", so the database adds the send job by itself."""
    row = {"organizer_id": organizer_id, "request_id": request_id, "sender": "bot", "body": body, "delivery": "waiting"}
    db().table("messages").insert(row).execute()


# Messenger and email (D-66, docs/CHANNELS.md) ----------------------------------------------
CHANNEL_KEYS = {"messenger": "fb_psid", "email": "email"}


def save_channel_update(channel: str, external_id: str) -> bool:
    """False means Messenger or the mailbox gave us this message before."""
    row = {"channel": channel, "external_id": external_id}
    return bool(db().table("channel_updates").upsert(row, on_conflict="channel,external_id", ignore_duplicates=True).execute().data)


def channel_organizer(channel: str, key: str) -> dict:
    """The organizer for this Messenger id or email address. Made the first time they write."""
    column = CHANNEL_KEYS[channel]
    db().table("organizers").upsert({"channel": channel, column: key}, on_conflict=column, ignore_duplicates=True).execute()
    fields = "id,channel,channel_name,fb_psid,email,contact_name,org_name,phone"
    return db().table("organizers").select(fields).eq(column, key).execute().data[0]


def set_channel_name(organizer_id: str, name: str) -> None:
    """The name Facebook shows. It never replaces the contact name that the organizer types."""
    db().table("organizers").update({"channel_name": name}).eq("id", organizer_id).execute()


def organizer_address(organizer_id: str) -> dict | None:
    """Where to send a reply: channel, tg_chat_id, fb_psid, email."""
    rows = db().table("organizers").select("id,channel,tg_chat_id,fb_psid,email").eq("id", organizer_id).limit(1).execute().data
    return rows[0] if rows else None


def confirm_channel_draft(draft_id: str, organizer_id: str) -> str:
    """Like confirm_draft, for Messenger and email organizers, who have no Telegram chat."""
    return _rpc("confirm_channel_draft", {"p_draft": draft_id, "p_organizer": organizer_id})
# The PDF read (job read_proposal).

def get_proposal_file(file_id: str) -> dict | None:
    rows = (db().table("proposal_files").select("id,organizer_id,r2_key,state,ai_result").eq("id", file_id).limit(1)
            .execute().data)
    return rows[0] if rows else None


def set_file_state(file_id: str, state: str) -> None:
    db().table("proposal_files").update({"state": state}).eq("id", file_id).execute()


def save_read(file_id: str, state: str, ai_result: dict) -> None:
    """The whole AI result, saved once. The PDF is never read again."""
    db().table("proposal_files").update({"state": state, "ai_result": ai_result}).eq("id", file_id).execute()


def save_draft(organizer_id: str, file_id: str, fields: dict, missing: list[str]) -> None:
    """One draft for each file. A second run of the same job adds nothing."""
    row = {"organizer_id": organizer_id, "file_id": file_id, "fields": fields, "missing": missing}
    db().table("drafts").upsert(row, on_conflict="file_id", ignore_duplicates=True).execute()


# Advice and the online check (jobs advice and fact_check).

def request_packages(request_id: str) -> list[dict]:
    rows = db().table("request_packages").select("position,name,amount,includes").eq("request_id", request_id).execute().data
    return sorted(rows, key=lambda p: p["position"])


def save_advice(request_id: str, advice: dict) -> None:
    db().table("requests").update({"advice": advice}).eq("id", request_id).execute()


def save_fact_check(request_id: str, fact_check: dict) -> None:
    db().table("requests").update({"fact_check": fact_check}).eq("id", request_id).execute()


# Admin dashboard.

def request_counts() -> list[dict]:
    return db().table("requests").select("status,score").limit(5000).execute().data
