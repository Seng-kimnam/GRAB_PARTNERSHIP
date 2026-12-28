"""After a request is sent, staff talk and the bot is silent on Telegram (D-79)."""
import pytest

from app.ai import match_question as match_question_mod
from app.bot import buttons, handlers, messages, parse_answers
from app.bot import reminders as bot_reminders
from tests.test_bot_faq import _btn, _txt, env  # noqa: F401

GROUP = -100888


def _request(db, status: str = "submitted") -> None:
    db.tables["requests"].append({"id": "req-1", "organizer_id": "org-1", "name": "Night Run", "status": status,
                                  "end_reason": None, "submitted_at": "2026-12-25T00:00:00+00:00"})


def _to_organizer(tg) -> list[str]:
    return [m["text"] for m in tg.sent if m["chat_id"] != GROUP]


@pytest.fixture
def no_ai(monkeypatch):
    def fail(*_args):
        raise AssertionError("AI must not be used")

    monkeypatch.setattr(match_question_mod, "match_question", fail)


@pytest.mark.parametrize("status", ["submitted", "info", "offered", "in_discussion", "expired", "approved"])
@pytest.mark.parametrize("text", ["When will you decide?", "hello", "Can you give us $8,000?", "What is my status?", "សួស្តី"])
def test_a_typed_message_goes_to_staff_with_no_reply(env, no_ai, status, text):  # noqa: F811
    db, tg = env
    _request(db, status)
    handlers.handle(_txt(111, text, msg_id=1))
    handlers.handle(_txt(111, "And one more thing", msg_id=2))

    assert _to_organizer(tg) == []
    assert [m["body"] for m in db.tables["messages"] if m["needs_reply"]] == [text, "And one more thing"]
    assert len([m for m in tg.sent if m["chat_id"] == GROUP]) == 1  # staff hear about the first one only
    assert db.tables["bot_questions"] == []
    assert bot_reminders.tell_busy("org-1") is False


@pytest.mark.parametrize(("status", "waits"), [("submitted", False), ("approved", False), ("info", True), ("offered", True)])
def test_a_thank_you_waits_for_staff_only_when_we_asked_something(env, no_ai, status, waits):  # noqa: F811
    db, tg = env
    _request(db, status)
    handlers.handle(_txt(111, "Ok, thank you!"))
    assert _to_organizer(tg) == []
    assert db.tables["messages"][-1]["needs_reply"] is waits


@pytest.mark.parametrize("status", [None, "declined", "closed"])
def test_the_bot_answers_when_no_request_is_open(env, status):  # noqa: F811
    db, tg = env
    if status:
        _request(db, status)
    handlers.handle(_txt(111, "hello"))
    assert _to_organizer(tg) == [messages.HELLO]


def test_the_menu_and_a_new_pdf_still_work(env, no_ai):  # noqa: F811
    db, tg = env
    _request(db)
    for text in ("/start", "/menu", "menu"):
        handlers.handle(_txt(111, text))
    assert _to_organizer(tg) == [messages.START, messages.MENU, messages.MENU]
    handlers.handle(_txt(111, "I want to send another pdf"))
    assert _to_organizer(tg)[-1] == messages.SEND_PDF.format(max=3)


def test_ask_a_question_gives_one_answer_for_each_tap(env, monkeypatch):  # noqa: F811
    db, tg = env
    _request(db)
    monkeypatch.setattr(match_question_mod, "match_question", lambda q, a: {"label": "answered", "answer_ids": [2]})
    handlers.handle(_btn(111, buttons.MENU_ASK))
    handlers.handle(_txt(111, "Which file type?", msg_id=1))
    assert _to_organizer(tg) == [messages.ASK_WHAT, "PDF up to 20 MB."]
    handlers.handle(_txt(111, "And for the photos?", msg_id=2))
    assert len(_to_organizer(tg)) == 2
    assert [m["body"] for m in db.tables["messages"] if m["needs_reply"]] == ["And for the photos?"]


def test_an_open_draft_still_gets_replies(env):  # noqa: F811
    db, tg = env
    _request(db)
    db.tables["drafts"].append({"id": "d-1", "organizer_id": "org-1", "file_id": "f-1", "status": "open", "missing": [], "fields": {}})
    handlers.handle(_txt(111, "hello"))
    assert _to_organizer(tg) == [messages.HELLO]


@pytest.mark.parametrize(("text", "expected"), [
    ("I want to send my pdf", True), ("Hello, can I upload another proposal?", True), ("send pdf", True), ("I'd like to submit a new proposal", True),
    ("Can you send me the file?", False), ("I want to send a Word file", False), ("We need the proposal back", False), ("pdf", False),
    ("Did you read my proposal?", False),
])
def test_asking_to_send_a_pdf(text, expected):
    assert bool(parse_answers.wants_to_send_pdf(text)) is expected
