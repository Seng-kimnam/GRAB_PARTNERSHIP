"""A staff reply from the portal goes back on the organizer's own channel (D-66). No real services are called.

The path: POST /conversations/{id}/messages saves it as "waiting", the database adds a send_message job, the job sends it.
"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services import jobs, mailbox, messenger, supabase, telegram
from tests.fakedb import FakeDB

AUTH = {"Authorization": "Bearer good"}
T, M, E = (f"00000000-0000-0000-0000-00000000000{n}" for n in "abc")
client = TestClient(app)


def said(n, organizer, kind="message", needs_reply=True):
    return {"id": n, "organizer_id": organizer, "sender": "organizer", "staff_id": None, "kind": kind, "body": f"m{n}", "offer_id": None,
            "needs_reply": needs_reply, "delivery": "sent", "created_at": f"2026-12-2{n}", "request_id": None}


@pytest.fixture
def world(monkeypatch):
    """sent holds (channel, to, text). Messenger answers with `status`."""
    monkeypatch.setattr(settings(), "messenger_page_token", "page-token")
    db = FakeDB(
        conversations=[{"organizer_id": o, "archived_at": None, "data": {}} for o in (T, M, E)],
        organizers=[{"id": T, "channel": "telegram", "tg_chat_id": 7, "contact_name": "Nary", "email": None},
                    {"id": M, "channel": "messenger", "fb_psid": "psid-1", "tg_chat_id": None, "contact_name": None, "email": None},
                    {"id": E, "channel": "email", "email": "dara@example.org", "tg_chat_id": None, "contact_name": None}],
        messages=[said(1, T), said(2, M), said(3, E)], settings=[{"id": 1, "quiet_hours": 24}], processing_jobs=[],
        staff=[{"user_id": "s1", "display_name": "Dara"}],
    )
    sent, graph = [], {"status": 200}

    def meta(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if graph["status"] == 200:
            sent.append(("messenger", body["recipient"]["id"], body["message"]["text"]))
        return httpx.Response(graph["status"], json={"message_id": "mid.1"})
    monkeypatch.setattr(messenger, "_transport", httpx.MockTransport(meta))
    monkeypatch.setattr(telegram, "send_message", lambda chat, text: sent.append(("telegram", chat, text)) or 99)
    monkeypatch.setattr(mailbox, "send", lambda to, subject, text, in_reply_to=None: sent.append(("email", to, text)) or "<x@y>")
    monkeypatch.setattr(supabase, "db", lambda: db)
    monkeypatch.setattr("app.bot.store.db", lambda: db)
    monkeypatch.setattr(supabase, "user_id_from_token", lambda t: "s1" if t == "good" else None)
    monkeypatch.setattr(supabase, "get_staff", lambda _: {"user_id": "s1", "display_name": "Dara", "role": "reviewer", "disabled_at": None})
    return db, sent, graph


def reply(organizer, text, reply_to=None):
    body = {"body": text} if reply_to is None else {"body": text, "reply_to": reply_to}
    answer = client.post(f"/api/v1/conversations/{organizer}/messages", json=body, headers=AUTH)
    assert answer.status_code == 200
    return answer.json()["id"]


def row(db, n):
    return next(m for m in db.tables["messages"] if m["id"] == n)


@pytest.mark.parametrize("organizer, channel, to", [(T, "telegram", 7), (M, "messenger", "psid-1"), (E, "email", "dara@example.org")])
def test_a_reply_goes_back_on_the_same_channel(world, organizer, channel, to):
    db, sent, _ = world
    n = reply(organizer, "Yes, we can.")
    row(db, n).setdefault("offer_id", None)
    assert row(db, n)["delivery"] == "waiting" and sent == []   # only the job sends it
    jobs.send_message({"message_id": n})
    assert sent == [(channel, to, "Yes, we can.")] and row(db, n)["delivery"] == "sent"
    jobs.send_message({"message_id": n})   # the same job again sends nothing
    assert len(sent) == 1


def test_a_reply_that_facebook_refuses_becomes_failed_not_sent(world):
    db, sent, graph = world
    graph["status"] = 400   # for example, their last message is older than 24 hours
    n = reply(M, "Hello")
    row(db, n).setdefault("offer_id", None)
    with pytest.raises(Exception) as error:
        jobs.send_message({"message_id": n})
    assert "page-token" not in str(error.value) and row(db, n)["delivery"] == "waiting"
    jobs._gave_up({"kind": "send_message", "input": {"message_id": n}})   # after the third try
    assert row(db, n)["delivery"] == "failed" and sent == []


def test_a_long_reply_reaches_messenger_complete(world):
    db, sent, _ = world
    text = "word " * 799 + "end."   # 3,999 characters. Messenger takes 2,000
    n = reply(M, text)
    row(db, n).setdefault("offer_id", None)
    jobs.send_message({"message_id": n})
    parts = [s[2] for s in sent]
    assert len(parts) >= 2 and all(len(p) <= messenger.MAX_TEXT for p in parts)
    assert " ".join(parts).split() == text.split()


@pytest.mark.parametrize("text, count", [("", 1), ("Hi", 1), ("x" * 2000, 1), ("x" * 2001, 2), ("ខ" * 4000, 2)])
def test_split_text(text, count):
    parts = messenger.split_text(text)
    assert len(parts) == count and "".join(parts) == text


def test_one_reply_answers_the_earlier_chat_messages_but_not_an_offer(world):
    db, _, _ = world
    db.tables["messages"] += [said(4, M, kind="typed_offer"), said(5, M), said(6, M)]
    reply(M, "Yes", reply_to=5)
    assert {n: row(db, n)["needs_reply"] for n in (2, 4, 5, 6, 1)} == {2: False, 4: True, 5: False, 6: True, 1: True}


def test_every_message_says_who_sent_it(world):
    db, _, _ = world
    n = reply(M, "Hello")
    db.tables["messages"].append({**said(9, M, needs_reply=False), "sender": "bot"})
    row(db, n).update(kind="message", needs_reply=False, created_at="2026-12-25")
    names = {(m["sender"], m["who"]) for m in client.get(f"/api/v1/conversations/{M}/messages", headers=AUTH).json()}
    assert names == {("organizer", "Organizer"), ("staff", "Dara"), ("bot", "Bot")}
    assert client.get(f"/api/v1/conversations/{E}/messages", headers=AUTH).json()[0]["who"] == "dara@example.org"
