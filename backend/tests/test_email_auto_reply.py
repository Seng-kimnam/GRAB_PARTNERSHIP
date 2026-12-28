"""Every email gets its answer: how a mail leaves (D-83), and accept, answers, YES and NO by email (D-84). Nothing sends a mail."""
from datetime import datetime, timedelta, timezone
from email import message_from_string, policy
import json

import httpx
import pytest

from app.bot import handlers, messages, store
from app.channels import email_flow
from app.config import settings
from app.services import jobs, mailbox, supabase
from tests.test_channels import FIELDS, _mail, on, world  # noqa: F401
from tests.test_email_replies import ME, _reply, mail  # noqa: F401
from tests.test_messenger_buttons import _request

FUTURE = "2999-01-02T16:59:00+00:00"


# How a mail leaves --------------------------------------------------------------------------

@pytest.fixture
def live(on, monkeypatch):  # noqa: F811
    """The live app. `asked` holds each request to our Supabase function, `answers` what it says back."""
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co/")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb-key")
    settings.cache_clear()
    asked, answers = [], [httpx.Response(200, json={"ok": True})]

    def function(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if isinstance(answers[0], Exception):
            raise answers[0]
        return answers[0]
    monkeypatch.setattr(mailbox, "_transport", httpx.MockTransport(function))
    monkeypatch.setattr(mailbox, "_smtp", lambda *a, **k: pytest.fail("Render blocks this"))
    return asked, answers


def test_the_live_app_sends_through_our_function(live):
    asked, _ = live
    message_id = mailbox.send("dara@example.org", "សំណើ Fun Run", "សួស្តី Dara\n.\n" + "long " * 300, in_reply_to="<abc@example.org>")
    assert str(asked[0].url) == "https://project.supabase.co/functions/v1/send-mail" and asked[0].headers["apikey"] == "sb-key"
    order = json.loads(asked[0].content)
    assert (order["user"], order["password"], order["to"]) == ("proposals@example.com", "app-password", "dara@example.org")
    assert order["mail"].isascii() and max(len(line) for line in order["mail"].split("\n")) < 200   # every mail server can carry it
    sent = message_from_string(order["mail"], policy=policy.default)
    assert sent["From"] == "Event Partner <proposals@example.com>" and sent["To"] == "dara@example.org" and sent["Date"]
    assert sent["Subject"] == "Re: សំណើ Fun Run" and sent["In-Reply-To"] == sent["References"] == "<abc@example.org>"   # the same mail thread
    assert sent["Auto-Submitted"] == "auto-replied" and sent["Message-ID"] == message_id
    assert sent.get_content().split() == ["សួស្តី", "Dara", "."] + ["long"] * 300


@pytest.mark.parametrize("answer, temporary, text", [
    (httpx.Response(503, json={"error": "login 454"}), True, "503, login 454"),
    (httpx.Response(502, json={"error": "login 535"}), False, "502, login 535"),   # for example a wrong app password
    (httpx.Response(502, json={"error": "no answer"}), False, "502, no answer"),   # maybe it was sent, so never twice
    (httpx.Response(404, json={"code": "NOT_FOUND"}), False, "404"),               # the function is not live
    (httpx.Response(503, text="<html>"), True, "503"),
    (httpx.ConnectError("x"), True, "ConnectError"), (httpx.ReadTimeout("x"), False, "ReadTimeout")])
def test_only_a_mail_that_was_not_sent_is_tried_again(live, answer, temporary, text):
    asked, answers = live
    answers[0] = answer
    with pytest.raises(mailbox.MailError) as error:
        mailbox.send("dara@example.org", "S", "T")
    assert str(error.value) == f"send failed ({text})" and error.value.temporary is temporary and len(asked) == 1


def test_your_computer_asks_gmail_itself(on, monkeypatch):  # noqa: F811
    told = []

    class Gmail:
        def __init__(self, host, port, **options): told.append((host, port, options["timeout"]))
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def login(self, *login): told.append(login)
        def send_message(self, msg): told.append(msg)
    monkeypatch.setattr(mailbox, "_smtp", Gmail)
    monkeypatch.setattr(mailbox, "_transport", httpx.MockTransport(lambda _: pytest.fail("only for the live app")))
    mailbox.send("dara@example.org", "Hi", "Hello")
    assert told[:2] == [("smtp.gmail.com", 465, 20), ("proposals@example.com", "app-password")]
    assert told[2]["To"] == "dara@example.org" and told[2]["Subject"] == "Hi" and told[2].get_content() == "Hello\n"


@pytest.fixture
def writer(world, monkeypatch):  # noqa: F811
    """Someone who writes by email. sent holds only the texts of our mails. rpc holds each database function call."""
    db, _ = world
    sent, db.rpc = [], []
    monkeypatch.setattr(mailbox, "send", lambda to, subject, text, in_reply_to=None: sent.append(text) or "<x@y>")
    monkeypatch.setattr(supabase, "_rpc", lambda name, values: db.rpc.append((name, values)))
    supabase.channel_organizer("email", ME)
    organizer_id = db.tables["organizers"][-1]["id"] = "organizer-1"   # the real ids are texts (uuid)
    store.update_organizer_contact(organizer_id, {"contact_name": "Dara Sok", "org_name": "Run Club", "phone": "012345678"})
    store.get_or_create_conversation(organizer_id)
    return db, sent, organizer_id


def _says(text, mid):
    return email_flow.handle(_reply(text, mid=f"<{mid}@example.org>"))


def _step(organizer_id):
    return store.get_or_create_conversation(organizer_id)["step"]


def _waiting(db):
    return [m["body"] for m in db.tables["messages"] if m.get("needs_reply")]


@pytest.mark.parametrize("temporary, state", [(True, "waiting"), (False, "failed")])
def test_a_reply_is_sent_later_after_a_short_problem(writer, monkeypatch, temporary, state):
    db, sent, organizer_id = writer
    good = mailbox.send

    def busy(*_, **__):
        raise mailbox.MailError("send failed (503)", temporary=temporary)
    monkeypatch.setattr(mailbox, "send", busy)
    handlers._send_reply_id(organizer_id, None, "Our offer", offer_id="o1")
    row = db.tables["messages"][-1]
    assert row["delivery"] == state
    monkeypatch.setattr(mailbox, "send", good)
    monkeypatch.setattr(supabase, "offer_delivered", lambda offer_id: None)
    row["created_at"] = "2026-01-01T00:00:00+00:00"
    jobs.send_message({"message_id": row["id"]})
    assert sent == ([f"Our offer\n\n{messages.CHANNEL_OFFER_HINT}"] if temporary else [])   # with the same words


# Answers and offers by email ----------------------------------------------------------------

def _asked(db, organizer_id):
    db.tables["requests"] = [{"id": "r1", "organizer_id": organizer_id, "name": "Fun Run", "status": "info"}]
    store.update_conversation(organizer_id, step="answer", data_updates={"answer": {"info_id": 7, "question_message_id": None}})


def test_an_answer_by_email_really_answers_the_question(writer):
    db, sent, organizer_id = writer
    _asked(db, organizer_id)
    _says("We bring two tents.", "a1")
    assert db.rpc == [("answer_info", {"p_info": 7, "p_chat": None, "p_organizer": organizer_id, "p_text": "We bring two tents."})]
    assert sent == [messages.ANSWER_RECEIVED] and _step(organizer_id) == "menu"
    assert "answer" not in store.get_or_create_conversation(organizer_id)["data"]


def test_a_thank_you_is_not_the_answer(writer):
    db, sent, organizer_id = writer
    _asked(db, organizer_id)
    _says("Thank you!", "a1")
    assert db.rpc == [] and sent == [] and _step(organizer_id) == "answer" and _waiting(db) == ["Thank you!"]


def test_a_late_answer_still_goes_to_staff(writer, monkeypatch):
    db, sent, organizer_id = writer
    _asked(db, organizer_id)

    def changed(name, values):
        raise supabase.RuleError("already_changed")
    monkeypatch.setattr(supabase, "_rpc", changed)
    _says("We bring two tents.", "a1")
    assert _waiting(db) == ["We bring two tents."] and sent == [] and _step(organizer_id) == "menu"


@pytest.mark.parametrize("text", ["ACCEPT", "Accept.", "I accept", "We accept your offer, thank you!", "Hello,\nWe accept.\nBest regards,\nDara Sok"])
def test_accept_by_email(writer, text):
    db, sent, organizer_id = writer
    _request(db, organizer_id)
    _says(text, "o1")
    assert db.rpc == [("accept_offer", {"p_offer": "o1", "p_chat": None, "p_organizer": organizer_id})]
    assert sent == [f"{messages.THANK_YOU} {messages.CONTACT_SOON.format(days=3, phone='012345678')}"] and _waiting(db) == []


@pytest.mark.parametrize("text", ["Yes", "Ok, thank you", "We accept, but we need $500 more", "Do we accept?", "We can't accept", "I accept the terms of the venue"])
def test_other_words_never_accept(writer, text):
    db, sent, organizer_id = writer
    _request(db, organizer_id)
    _says(text, "o1")
    assert db.rpc == [] and sent == [] and _waiting(db) == [text]


def test_accept_with_two_open_offers_goes_to_staff(writer):
    db, _, organizer_id = writer
    _request(db, organizer_id)
    db.tables["requests"].append({"id": "r2", "organizer_id": organizer_id, "name": "Gala", "status": "offered"})
    db.tables["offers"].append({"id": "o2", "request_id": "r2", "amount": 5, "includes": "x", "status": "open", "ends_at": FUTURE})
    _says("I accept", "o1")
    assert db.rpc == [] and _waiting(db) == ["I accept"]


# An open proposal by email ------------------------------------------------------------------

def test_yes_works_after_a_staff_message(mail):  # noqa: F811
    db, sent, confirmed = mail
    email_flow.handle(_reply("1. 1200\n2. $3000", mid="<d1@example.org>"))
    assert db.tables["conversations"][0]["step"] == "ch_confirm", sent[-1]
    supabase.set_quiet_until(db.tables["organizers"][0]["id"], (datetime.now(timezone.utc) + timedelta(hours=20)).isoformat())
    count = len(sent)
    email_flow.handle(_reply("Sure, call me at 5", mid="<q1@example.org>"))   # for staff, so the bot is silent
    assert len(sent) == count and "Sure, call me at 5" in _waiting(db) and confirmed == []
    email_flow.handle(_reply("YES", mid="<q2@example.org>"))
    assert confirmed == ["d1"] and sent[-1][2].startswith("Thank you! We received")


def _same_pdf_again(mid):
    email_flow.handle(mailbox.parse(_mail().replace(b"<abc@", f"<{mid}@".encode())))


def test_a_new_pdf_repeats_the_open_question(mail):  # noqa: F811
    db, sent, _ = mail
    question = sent[-1][2]
    _same_pdf_again("again1")
    assert sent[-1][2] == f"{messages.CHANNEL_FINISH_FIRST}\n\n{question}" and len(db.tables["proposal_files"]) == 1
    email_flow.handle(_reply("1. 1200\n2. $3000", mid="<d1@example.org>"))
    summary = sent[-1][2]
    _same_pdf_again("again2")
    assert sent[-1][2] == f"{messages.CHANNEL_FINISH_FIRST}\n\n{summary}" and summary.endswith(messages.CHANNEL_CONFIRM)


def test_a_new_pdf_asks_for_the_contact_details_again(writer):
    db, sent, organizer_id = writer
    db.tables["organizers"][-1].update(contact_name=None, org_name=None, phone=None)
    db.tables["drafts"] = [{"id": "d1", "organizer_id": organizer_id, "file_id": "f1", "status": "open", "missing": [], "fields": {**FIELDS}}]
    _same_pdf_again("again1")
    assert sent == [f"{messages.CHANNEL_FINISH_FIRST}\n\n{messages.CONTACT}"] and _step(organizer_id) == "ch_contact"
    _says("NO", "n1")
    assert db.tables["drafts"][0]["status"] == "dropped" and sent[-1] == messages.CHANNEL_CANCELLED


def test_no_cancels_before_all_details_are_there(mail):  # noqa: F811
    db, sent, _ = mail
    assert db.tables["conversations"][0]["step"] == "ch_details"
    email_flow.handle(_reply("NO", mid="<n1@example.org>"))
    assert db.tables["drafts"][0]["status"] == "dropped" and sent[-1][2] == messages.CHANNEL_CANCELLED


def test_a_text_finds_a_read_that_is_stuck(writer):
    db, sent, organizer_id = writer
    db.tables["proposal_files"] = [{"id": "f1", "organizer_id": organizer_id, "state": "reading", "created_at": "2026-01-01T00:00:00+00:00"}]
    store.try_set_reading_state(organizer_id, "f1")
    _says("Hello?", "s1")
    assert sent == [messages.CANT_READ] and _step(organizer_id) == "menu"


def test_an_endless_auto_reply_is_stopped(writer):
    db, sent, _ = writer
    results = []
    for n in range(email_flow.MAX_REPLIES_A_DAY + 5):
        results.append(_says("I am on holiday", f"h{n}"))
        for message in db.tables["messages"]:
            message["created_at"] = datetime.now(timezone.utc).isoformat()   # the real table does this by itself
    assert len(sent) == email_flow.MAX_REPLIES_A_DAY and results[-1] == "too_many"
    assert _waiting(db) == ["I am on holiday"] * 5   # staff still see every mail
    db.tables["settings"][0]["max_proposals_per_day"] = 20
    assert email_flow.max_replies() == 80
