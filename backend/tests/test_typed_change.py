"""They type a change under the summary, "It's 3000 people" (D-72). The AI is always fake here."""
import json

import pytest

from app.ai import read_change
from app.bot import buttons, messages
from app.config import settings
from tests.test_channels import FIELDS, _read_done, _shown, _tap, _text, on, world  # noqa: F401
from tests.test_messenger_buttons import me  # noqa: F401

FULL = {**FIELDS, "people": 3200}


@pytest.fixture
def ai(monkeypatch):
    """ai.says is what the AI answers. ai.asked holds what it got."""
    class Ai:
        says, asked = [], []

        def ask(self, rules, prompt):
            self.asked.append(json.loads(prompt))
            return self.says if isinstance(self.says, str) else json.dumps({"changes": [{"detail": d, "value": v} for d, v in self.says]})
    fake = Ai()
    fake.asked = []
    monkeypatch.setattr(settings(), "ai_gateway_api_key", "k")
    monkeypatch.setattr(settings(), "ai_gateway_model", "m")
    monkeypatch.setattr(read_change.gateway, "ask", fake.ask)
    return fake


@pytest.fixture
def summary(me, monkeypatch, ai):  # noqa: F811
    db, sent, organizer_id = me
    _read_done(db, sent, monkeypatch, FULL)
    assert "3,200 people" in sent[-1][2]
    return db, sent


def _fields(db):
    return db.tables["drafts"][0]["fields"]


def test_a_typed_change_is_saved_and_shown(summary, ai):
    db, sent = summary
    ai.says = [("people", "3000")]
    _text("It’s 3000 people", "c1")
    assert sent[-1][2].startswith("Done! I changed the number of people.\n\nPlease check your details:") and "3,000 people" in sent[-1][2]
    assert _fields(db)["people"] == 3000 and list(_shown(db)) == ["Confirm", "Edit"]
    assert db.rpc == []   # nothing is sent to Grab without Confirm
    _tap(db, "Confirm")
    assert db.rpc[0][0] == "confirm_channel_draft"


def test_two_changes_and_a_question_that_is_a_change(summary, ai):
    db, sent = summary
    ai.says = [("people", "3k"), ("venue", "Olympic Stadium")]
    _text("Can you change it to 3k people at Olympic Stadium?", "c1")
    assert "I changed the number of people and the venue." in sent[-1][2]
    assert (_fields(db)["people"], _fields(db)["venue"]) == (3000, "Olympic Stadium")


@pytest.mark.parametrize("text, says", [
    ("It's 3000 people", [("people", "5000")]),               # not in the message
    ("It's 3,000 people", [("people", "3")]),                 # only a part of the number
    ("It's 3000 people", [("status", "3000")]), ("It's 3000 people", [("contact_name", "people")]),
    ("looks good", []), ("It's 3000 people", "I approve it!"), ("It's 3000 people", "")])
def test_anything_wrong_changes_nothing(summary, ai, text, says):
    db, sent = summary
    before = dict(_fields(db))
    ai.says = says
    _text(text, "c1")
    assert _fields(db) == before and sent[-1][2].startswith(messages.CHANGE_NOT_CLEAR) and list(_shown(db)) == ["Confirm", "Edit"]


@pytest.mark.parametrize("text", ["500 more people", "3 thousand people"])
def test_a_number_that_is_not_the_new_value_is_asked(summary, ai, text):
    db, sent = summary
    ai.says = [("people", text.split()[0])]
    _text(text, "c1")
    assert sent[-1][2] == messages.ASK_PEOPLE and _fields(db)["people"] == 3200
    _text("3700", "c2")
    assert _fields(db)["people"] == 3700


def test_a_detail_without_a_value_is_asked(summary, ai):
    db, sent = summary
    ai.says = [("event_date", "")]
    _text("I want to change the date", "c1")
    assert sent[-1][2] == messages.ASK_DATE
    _text("20 March 2027", "c2")
    assert _fields(db)["event_date"] == "2027-03-20" and len(ai.asked) == 1


def test_a_wrong_value_says_why(summary, ai):
    db, sent = summary
    ai.says = [("event_date", "1 January 2020")]
    _text("the date is 1 January 2020", "c1")
    assert not sent[-1][2].startswith("Done") and "Please check your details" in sent[-1][2] and _fields(db)["event_date"] == FULL["event_date"]


def test_the_support_amount(summary, ai):
    db, sent = summary
    ai.says = [("support", "$3,000")]
    _text("we need $3,000", "c1")
    assert _fields(db)["support_amount"] == 3000 and "I changed the support." in sent[-1][2]
    ai.says = [("support", "promo codes")]
    _text("we want promo codes", "c2")
    assert _fields(db)["support_amount"] == 3000 and sent[-1][2] == messages.SUPPORT_QUESTION   # never turned into 0


def test_after_edit_they_can_type_a_sentence(summary, ai):
    db, sent = summary
    _tap(db, "Edit")
    _tap(db, "People")
    ai.says = [("people", "3000")]
    _text("It's 3000 people", "c1")
    assert _fields(db)["people"] == 3000 and set(ai.asked[-1]["details"]) == {"people"}


def test_the_ai_never_sees_the_contact_details(summary, ai):
    _text("It's 3000 people, call 012 345 678 or a@b.com", "c1")
    seen = json.dumps(ai.asked[-1])
    assert set(ai.asked[-1]["details"]) == {k for k, _ in buttons.EDIT_FIELD_LABELS} | {"support"}
    assert not any(private in seen for private in ("Dara", "012345678", "012 345 678", "a@b.com"))


def test_without_ai_the_bot_says_what_to_do(summary, ai, monkeypatch):
    _, sent = summary
    monkeypatch.setattr(settings(), "ai_gateway_api_key", "")
    _text("It's 3000 people", "c1")
    assert sent[-1][2].startswith(messages.CHANGE_NOT_CLEAR) and ai.asked == []


def test_confirmed_while_the_ai_was_thinking(summary, ai, monkeypatch):
    db, sent = summary

    def slow(rules, prompt):
        db.tables["drafts"][0]["status"] = "submitted"
        return '{"changes": [{"detail": "people", "value": "3000"}]}'
    monkeypatch.setattr(read_change.gateway, "ask", slow)
    count = len(sent)
    _text("It's 3000 people", "c1")
    assert _fields(db)["people"] == 3200 and len(sent) == count
