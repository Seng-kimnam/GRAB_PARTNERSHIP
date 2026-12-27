"""Reminders are sent once (test cases 6.1 to 6.6), with fixed dates. No real services are called."""
from datetime import datetime

import pytest

from app.bot import buttons, store
from app.config import settings
from app.services import reminders, supabase, telegram
from tests.fakedb import FakeDB

NOW = datetime.fromisoformat("2026-12-25T10:00:00+07:00")  # a Friday


def request(rid, status, status_at, score=80, reminded=None):
    return {"id": rid, "code": rid, "name": "Fair", "organizer_id": "o1", "status": status, "status_at": status_at,
            "submitted_at": status_at, "score": score, "staff_reminded_at": reminded}


@pytest.fixture
def world(monkeypatch):
    fake = FakeDB(
        organizers=[{"id": "o1", "tg_chat_id": 111, "contact_name": "Sophea", "org_name": "Club", "phone": "012345678"}],
        conversations=[{"organizer_id": "o1", "step": "menu", "data": {}, "quiet_until": None, "busy_told_at": None}],
        settings=[{"id": 1, "group_alerts": True}], rules_versions=[{"version": 1, "low_score_below": 60}],
        requests=[request("R1", "submitted", "2026-12-22T09:00:00+07:00"),
                  request("R2", "submitted", "2026-12-23T09:00:00+07:00"),
                  request("R3", "submitted", "2026-12-21T09:00:00+07:00", score=40),
                  request("R4", "info", "2026-12-22T09:00:00+07:00"),
                  request("R5", "offered", "2026-12-20T09:00:00+07:00")],
        info_requests=[{"id": 1, "request_id": "R4", "question": "How many guests?",
                        "asked_at": "2026-12-22T09:00:00+07:00", "answered_at": None, "reminded_at": None}],
        offers=[{"id": "of1", "request_id": "R5", "amount": 4000.0, "includes": "Booth", "status": "open", "reminded_at": None,
                 "ends_at": "2026-12-26T23:59:00+07:00", "delivered_at": "2026-12-20T09:00:00+07:00"}],
    )
    sent = []
    sent_buttons = []
    monkeypatch.setattr(supabase, "db", lambda: fake)
    monkeypatch.setattr(store, "db", lambda: fake)
    monkeypatch.setattr(telegram, "send_message", lambda chat, text: sent.append((chat, text)) or 1)
    monkeypatch.setattr(
        telegram,
        "send_buttons",
        lambda chat, text, markup: sent_buttons.append((chat, text, markup)) or (len(sent_buttons) + 10),
    )
    monkeypatch.setattr(settings(), "telegram_staff_group_id", -100)
    fake.sent = sent
    fake.sent_buttons = sent_buttons
    return fake


def test_each_reminder_once(world):
    reminders.run(NOW)
    reminders.run(NOW)
    assert world.sent == [(-100, "Reminder: R1 Fair has waited 3 working days for review.")]
    assert [m["body"] for m in world.tables["messages"]] == [
        "Reminder: we still need your answer about Fair.\n\nHow many guests?",
        "Reminder: our offer of $4,000 for Fair ends on 26 December 2026.",
    ]
    assert len(world.sent_buttons) == 2
    assert world.sent_buttons[0][2] == buttons.answer_keyboard(1)
    assert world.sent_buttons[1][2] == buttons.offer_keyboard("of1")


def test_weekend_days_do_not_count():
    friday = datetime.fromisoformat("2026-12-18T09:00:00+07:00")
    assert reminders.working_days(friday, datetime.fromisoformat("2026-12-21T09:00:00+07:00")) == 1


def test_no_staff_group_yet(world, monkeypatch):
    monkeypatch.setattr(settings(), "telegram_staff_group_id", 0)
    reminders.run(NOW)
    assert world.sent == [] and world.tables["requests"][0]["staff_reminded_at"] is None


def test_one_failing_reminder_does_not_stop_the_others(world, monkeypatch):
    world.tables["requests"].insert(0, request("R0", "submitted", "2026-12-21T09:00:00+07:00"))

    def send(chat, text):
        if "R0" in text:
            raise telegram.TelegramError("chat not found", error_code=400)
        world.sent.append(text)
        return 1
    monkeypatch.setattr(telegram, "send_message", send)
    reminders.run(NOW)
    assert world.sent == ["Reminder: R1 Fair has waited 3 working days for review."]
    assert len(world.sent_buttons) == 2
    assert world.tables["requests"][0]["staff_reminded_at"] is None  # not sent, so the next run tries again


def test_after_a_timeout_it_is_not_sent_again(world, monkeypatch):
    tries = []

    def send(chat, text):
        tries.append(text)
        raise telegram.TelegramError("timed out; result is unknown")
    monkeypatch.setattr(telegram, "send_message", send)
    reminders.run(NOW)
    reminders.run(NOW)
    assert len(tries) == 1


def test_two_runs_at_the_same_time_send_once(world, monkeypatch):
    def send(chat, text):
        world.sent.append(text)
        if len(world.sent) == 1:
            reminders.run(NOW)  # the second run starts while the first one is still sending
        return 1
    monkeypatch.setattr(telegram, "send_message", send)
    reminders.run(NOW)
    assert len(world.sent) == 1 and len(world.sent_buttons) == 2


def test_a_new_wait_gets_a_new_reminder(world):
    world.tables["requests"][0]["staff_reminded_at"] = "2026-12-10T09:00:00+07:00"  # from before this status
    reminders.run(NOW)
    reminders.run(NOW)
    assert len(world.sent) == 1
