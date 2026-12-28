"""/clear deletes the newest messages on Telegram, and nothing in the portal (D-81)."""
from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from app.bot import handlers, messages
from app.services import telegram
from tests.test_bot_faq import _txt, env  # noqa: F401


@pytest.fixture
def cleared(monkeypatch):
    calls = []
    monkeypatch.setattr(telegram, "delete_messages", lambda chat_id, ids: calls.append((chat_id, ids)))
    return calls


def _old(db, tg_id, hours, **more):
    at = datetime.now(timezone.utc) - timedelta(hours=hours)
    db.tables["messages"].append({"id": tg_id, "organizer_id": "org-1", "sender": "bot", "body": "Hello", "needs_reply": False,
                                  "tg_message_id": tg_id, "created_at": at.isoformat(), **more})


def test_clear_deletes_two_days_and_shows_the_menu(env, cleared):  # noqa: F811
    db, tg = env
    _old(db, 5, 100)
    _old(db, 10, 40)
    _old(db, 12, 1)
    handlers.handle(_txt(111, "/clear", msg_id=14))
    assert cleared == [(111, [10, 11, 12, 13, 14])]           # 5 is too old for Telegram
    assert tg.sent[-1]["text"] == messages.MENU and tg.sent[-1]["tg_id"] not in cleared[0][1]
    assert {5, 10, 12} <= {m["tg_message_id"] for m in db.tables["messages"]}   # the portal keeps them


@pytest.mark.parametrize(("status", "kept"), [("offered", True), ("info", True), ("declined", False)])
def test_clear_keeps_the_buttons_they_still_need(env, cleared, status, kept):  # noqa: F811
    db, _ = env
    db.tables["requests"].append({"id": "req-1", "organizer_id": "org-1", "name": "Night Run", "status": status,
                                  "end_reason": None, "submitted_at": "2026-12-25T00:00:00+00:00"})
    _old(db, 10, 2)
    _old(db, 11, 1, request_id="req-1")
    handlers.handle(_txt(111, "/clear", msg_id=12))
    assert (11 not in cleared[0][1]) is kept and 10 in cleared[0][1]


def test_clear_in_a_new_chat_deletes_only_itself(env, cleared):  # noqa: F811
    handlers.handle(_txt(111, "/clear", msg_id=3))
    assert cleared == [(111, [3])]


def test_delete_messages_sends_100_at_a_time_and_goes_on_after_an_error():
    sizes = []

    def handler(request: httpx.Request) -> httpx.Response:
        ids = json.loads(request.content)["message_ids"]
        sizes.append((len(ids), ids[-1]))
        if len(sizes) == 1:
            return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "Bad Request"})
        return httpx.Response(200, json={"ok": True, "result": True})

    telegram._transport = httpx.MockTransport(handler)
    try:
        telegram.delete_messages(111, list(range(1, 251)))
    finally:
        telegram._transport = None
    assert sizes == [(100, 250), (100, 150), (50, 50)]


def test_removing_buttons_from_a_cleared_message_is_fine():
    gone = {"ok": False, "error_code": 400, "description": "Bad Request: message to edit not found"}
    telegram._transport = httpx.MockTransport(lambda r: httpx.Response(400, json=gone))
    try:
        telegram.remove_buttons(111, 5)
    finally:
        telegram._transport = None
