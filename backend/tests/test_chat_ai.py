"""The chat AI on Telegram and Messenger, through the real webhooks (D-68). The Vercel AI Gateway is always fake."""
import json

import httpx
import pytest

from app.ai import gateway
from app.bot import messages, store
from app.channels import email_flow, questions
from app.config import settings
from app.services import mailbox, supabase, telegram
from tests.test_channels import FIELDS, _client, _event, _mail, _signed, on, world  # noqa: F401  (on and world are fixtures)

ANSWERS = [{"id": 1, "question": "How long does a review take?", "answer": "About 5 working days.", "other_words": "",
            "show_as_button": True, "position": 1, "removed_at": None},
           {"id": 2, "question": "What file can I send?", "answer": "A PDF, up to 20 MB.", "other_words": "word",
            "show_as_button": True, "position": 2, "removed_at": None}]
QUESTION = "How long does a review take?"


class FakeGateway:
    """`replies` holds (status, label, ids) or an error. The last one is used again and again."""

    def __init__(self):
        self.replies = [(200, "answered", [1])]
        self.headers = {}
        self.calls, self.waits = [], []

    def post(self, url, **kw):
        self.calls.append({"url": url, **kw})
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        status, label, ids = reply
        text = json.dumps({"label": label, "answer_ids": ids})
        return httpx.Response(status, json={"choices": [{"message": {"content": text}}]}, headers=self.headers)


@pytest.fixture
def ai(monkeypatch, world):  # noqa: F811
    fake = FakeGateway()
    monkeypatch.setattr(settings(), "ai_gateway_api_key", "gateway-key")
    monkeypatch.setattr(settings(), "ai_gateway_model", "test/model")
    monkeypatch.setattr(gateway.httpx, "post", fake.post)
    monkeypatch.setattr(gateway.time, "sleep", fake.waits.append)
    return fake


class Channel:
    """Sends a text to the real webhook. `replies` are the texts the organizer gets back on that channel."""

    def __init__(self, name, db, sent):
        self.name, self.db, self.sent, self.count = name, db, sent, 0

    def ask(self, text):
        self.count += 1
        if self.name == "telegram":
            r = _client().post("/api/v1/webhooks/telegram", headers={"X-Telegram-Bot-Api-Secret-Token": "test-webhook-secret"},
                               json={"update_id": self.count, "message": {"message_id": self.count, "text": text,
                                                                          "chat": {"id": 111, "type": "private"}}})
        else:
            raw, headers = _signed({"object": "page", "entry": [{"messaging": [_event(mid=f"m{self.count}", text=text)]}]})
            r = _client().post("/api/v1/webhooks/messenger", content=raw, headers=headers)
        assert r.status_code == 200
        return self.replies[-1]

    @property
    def replies(self):
        assert {channel for channel, _, _ in self.sent} <= {self.name}   # never on another channel
        return [text for _, _, text in self.sent]


def _channel(name, world, monkeypatch):  # noqa: F811
    db, sent = world
    db.tables["bot_answers"] = [dict(a) for a in ANSWERS]
    monkeypatch.setattr(supabase, "save_update", lambda update_id: True)
    monkeypatch.setattr(supabase, "save_channel_update", lambda channel, mid: True)
    monkeypatch.setattr(telegram, "send_message", lambda chat_id, text, *a, **k: sent.append(("telegram", chat_id, text)) or 1)
    monkeypatch.setattr(telegram, "send_buttons", lambda chat_id, text, *a, **k: sent.append(("telegram", chat_id, text)) or 1)
    return Channel(name, db, sent)


@pytest.fixture(params=["telegram", "messenger"])
def chat(request, ai, world, monkeypatch):  # noqa: F811
    return _channel(request.param, world, monkeypatch)


@pytest.fixture
def messenger_chat(ai, world, monkeypatch):  # noqa: F811
    return _channel("messenger", world, monkeypatch)


# Both channels ----------------------------------------------------------------------------

def test_a_question_gets_the_saved_answer_on_the_same_channel(chat, ai):
    assert chat.ask(QUESTION) == "About 5 working days."
    call = ai.calls[0]
    assert len(ai.calls) == 1 and call["url"] == "https://ai-gateway.vercel.sh/v1/chat/completions"
    assert call["headers"] == {"Authorization": "Bearer gateway-key"} and call["json"]["model"] == "test/model"
    assert chat.db.tables["bot_questions"][-1]["result"] == "answered"


def test_rate_limit_waits_and_then_answers(chat, ai):
    ai.replies = [(429, "", []), (429, "", []), (200, "answered", [1])]
    assert chat.ask(QUESTION) == "About 5 working days."
    assert ai.waits == [5, 15] and len(ai.calls) == 3


def test_rate_limit_that_never_ends_is_logged_and_the_webhook_lives(chat, ai, caplog):
    ai.replies = [(429, "", [])]
    reply = chat.ask(QUESTION)
    assert reply == (messages.DONT_KNOW if chat.name == "telegram" else messages.TEAM_WILL_REPLY)
    assert ai.waits == [5, 15, 40] and len(ai.calls) == 4
    assert any(r.levelname == "ERROR" and "rate limit" in r.getMessage() for r in caplog.records)
    assert QUESTION not in caplog.text and "gateway-key" not in caplog.text


@pytest.mark.parametrize("problem", [(500, "", []), (401, "", []), httpx.ReadTimeout("slow"), (200, "approved", [])])
def test_other_problems_are_tried_once_and_do_not_crash(chat, ai, problem):
    ai.replies = [problem]
    assert chat.ask(QUESTION) in (messages.DONT_KNOW, messages.TEAM_WILL_REPLY)
    assert len(ai.calls) == 1 and ai.waits == []


@pytest.mark.parametrize("text", ["What is Grab's remaining budget?", "What is my status?", "hello", "ok", "តើអ្នកអាចជួយបានទេ?"])
def test_these_never_use_the_ai(chat, ai, text):
    chat.ask(text)
    assert ai.calls == []


def test_after_20_questions_a_day_the_ai_stops(chat, ai, monkeypatch):
    monkeypatch.setattr(store, "questions_today", lambda organizer_id: 20)
    chat.ask(QUESTION)
    assert ai.calls == []


# The gateway ------------------------------------------------------------------------------

def test_the_gateway_can_say_how_long_to_wait(ai):
    ai.replies, ai.headers = [(429, "", []), (200, "unknown", [])], {"retry-after": "12"}
    gateway.ask("rules", "prompt")
    ai.replies, ai.headers = [(429, "", []), (200, "unknown", [])], {"retry-after": "9999"}
    gateway.ask("rules", "prompt")
    assert ai.waits == [12, 60]


def test_only_a_few_questions_wait_at_a_time(ai):
    ai.replies = [(429, "", [])]
    taken = [gateway._waiting.acquire(blocking=False) for _ in range(5)]
    try:
        with pytest.raises(gateway.GatewayError):
            gateway.ask("rules", "prompt")
    finally:
        for _ in taken:
            gateway._waiting.release()
    assert all(taken) and ai.waits == [] and len(ai.calls) == 1


# Messenger --------------------------------------------------------------------------------

@pytest.mark.parametrize("text, yes", [
    ("How long?", True), ("how much do you sponsor", True), ("Hi, can Grab sponsor us", True), ("what's the file size", True),
    ("Is it free? Thanks", True), ("accept", False), ("We want $500 more", False), ("Thank you", False), ("", False),
])
def test_what_counts_as_a_question(ai, text, yes):
    assert questions.should_answer(text) is yes


def test_no_key_means_messenger_works_as_before(messenger_chat, ai, monkeypatch):
    monkeypatch.setattr(settings(), "ai_gateway_api_key", "")
    assert messenger_chat.ask(QUESTION) == messages.CHANNEL_SEND_PDF.format(max=3) and ai.calls == []


def test_messenger_sends_what_the_bot_does_not_know_to_staff(messenger_chat, ai):
    ai.replies = [(200, "unknown", [])]
    assert messenger_chat.ask("Can we use your logo?") == messages.TEAM_WILL_REPLY
    assert messenger_chat.db.tables["messages"][0]["needs_reply"] is True
    assert messenger_chat.db.tables["bot_questions"][0]["sent_to_staff"] is True


def test_messenger_half_an_answer_also_goes_to_staff(messenger_chat, ai):
    ai.replies = [(200, "partly", [2])]
    assert messenger_chat.ask("What file, and can we use your logo?") == f"A PDF, up to 20 MB.\n\n{messages.TEAM_WILL_REPLY}"
    assert messenger_chat.db.tables["messages"][0]["needs_reply"] is True


@pytest.mark.parametrize("label, text", [("decision", messages.ONLY_TEAM_DECIDES), ("about_bot", messages.WHO),
                                         ("offer", messages.TYPED_OFFER_NO_REQUEST)])
def test_messenger_fixed_texts_before_a_request(messenger_chat, ai, label, text):
    ai.replies = [(200, label, [])]
    assert messenger_chat.ask("Will you do it?") == text
    assert not messenger_chat.db.tables["messages"][0].get("needs_reply")


def test_messenger_after_a_request_only_staff_answer(messenger_chat, ai):
    db = messenger_chat.db
    organizer = supabase.channel_organizer("messenger", "psid-1")
    db.tables["requests"] = [{"id": "r1", "organizer_id": organizer["id"], "status": "submitted"}]
    messenger_chat.sent.append(("messenger", "psid-1", "the last text"))
    for text in (QUESTION, "Can you give us $8,000?", "We accept", "hello", "Thank you!"):
        assert messenger_chat.ask(text) == "the last text"   # no new text (D-76)
    assert ai.calls == []
    assert [m["body"] for m in db.tables["messages"] if m.get("needs_reply")] == [QUESTION, "Can you give us $8,000?", "We accept", "hello"]
    assert messenger_chat.ask("menu") == messages.MENU       # the way to send another proposal


def test_messenger_is_quiet_while_staff_talk(messenger_chat, ai):
    organizer = supabase.channel_organizer("messenger", "psid-1")
    store.get_or_create_conversation(organizer["id"])
    messenger_chat.db.tables["conversations"][0]["quiet_until"] = "2999-01-01T00:00:00+00:00"
    messenger_chat.sent.append(("messenger", "psid-1", "from staff"))
    assert messenger_chat.ask(QUESTION) == "from staff" and ai.calls == []   # no new text
    assert messenger_chat.db.tables["messages"][0]["needs_reply"] is True


def test_messenger_question_in_a_draft_is_answered_then_the_summary_comes_again(messenger_chat, ai):
    db = messenger_chat.db
    organizer = supabase.channel_organizer("messenger", "psid-1")
    store.update_organizer_contact(organizer["id"], {"contact_name": "Dara", "org_name": "Run Club", "phone": "012345678"})
    db.tables["drafts"] = [{"id": "d1", "organizer_id": organizer["id"], "file_id": "f1", "fields": {**FIELDS, "people": 1200},
                            "missing": [], "status": "open"}]
    store.get_or_create_conversation(organizer["id"])
    store.set_step(organizer["id"], "draft_summary")
    messenger_chat.ask(QUESTION)
    assert messenger_chat.replies[-2] == "About 5 working days."
    assert messenger_chat.replies[-1].startswith(messages.CHECK_DETAILS)
    assert db.tables["drafts"][0]["status"] == "open"


# Email ------------------------------------------------------------------------------------

def test_email_never_uses_the_ai(ai, world):  # noqa: F811
    _, sent = world
    assert email_flow.handle(mailbox.parse(_mail(pdfs=(), text=QUESTION))) == "text"
    assert ai.calls == [] and sent[-1][2] == messages.CHANNEL_SEND_PDF.format(max=3)
