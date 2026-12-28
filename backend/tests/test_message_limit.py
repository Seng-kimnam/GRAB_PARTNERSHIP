"""One organizer can't send the bot too many messages in a minute (D-64)."""
import pytest

from app.bot import buttons, handlers, messages
from app.config import Settings, settings
from app.services import limits
from tests.test_bot_faq import _btn, _txt, env  # noqa: F401


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limits.time, "monotonic", lambda: now[0])
    return now


def test_the_limit_is_20_until_we_change_it(monkeypatch):
    monkeypatch.delenv("ORGANIZER_MESSAGES_PER_MINUTE", raising=False)
    assert Settings(_env_file=None).organizer_messages_per_minute == 20
    monkeypatch.setenv("ORGANIZER_MESSAGES_PER_MINUTE", "5")
    assert Settings(_env_file=None).organizer_messages_per_minute == 5


def test_message_21_is_stopped_and_the_bot_says_it_once(env, clock):
    db, tg = env
    for _ in range(20):
        handlers.handle(_txt(111, "hello"))
    saved, sent = len(db.tables["messages"]), len(tg.sent)
    for _ in range(5):
        handlers.handle(_txt(111, "hello"))
    assert [m["text"] for m in tg.sent[sent:]] == [
        "You are sending messages too fast. Please wait a minute, then send your last message again, or type /menu."]
    assert len(db.tables["messages"]) == saved

    # another organizer is not affected
    handlers.handle(_txt(222, "hello"))
    assert tg.sent[-1]["chat_id"] == 222 and tg.sent[-1]["text"] != messages.TOO_FAST

    # a minute later it works again
    clock[0] += 60
    handlers.handle(_txt(111, "hello"))
    assert tg.sent[-1]["chat_id"] == 111 and tg.sent[-1]["text"] != messages.TOO_FAST


def test_button_taps_count_too(env, clock, monkeypatch):
    db, tg = env
    monkeypatch.setattr(settings(), "organizer_messages_per_minute", 2)
    handlers.handle(_txt(111, "hello"))
    handlers.handle(_btn(111, buttons.ASK_GRAB_PREFIX))
    rows = len(db.tables["messages"])
    handlers.handle(_btn(111, buttons.ASK_GRAB_PREFIX))
    assert tg.sent[-1]["text"] == messages.TOO_FAST and len(db.tables["messages"]) == rows


def test_the_minute_moves_and_old_chats_are_forgotten(clock, monkeypatch):
    monkeypatch.setattr(settings(), "organizer_messages_per_minute", 2)
    assert limits.check_message_limit(1) == "ok"
    clock[0] += 40
    assert limits.check_message_limit(1) == "ok"
    assert [limits.check_message_limit(1) for _ in range(2)] == ["tell", "stop"]
    clock[0] += 20   # only the first one is older than a minute
    assert [limits.check_message_limit(1) for _ in range(2)] == ["ok", "stop"]
    clock[0] += 60
    limits.check_message_limit(2)
    assert list(limits._sent) == [2] and not limits._told
