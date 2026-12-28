"""Messenger has the same buttons as Telegram, and a tap runs the same code (D-69). Facebook is always fake."""
import pytest

from app.bot import after_read, buttons, handlers, messages, store
from app.channels import messenger_flow, outbox
from app.services import jobs, messenger, supabase, telegram
from tests.test_channels import FIELDS, PDF, _client, _event, _read_done, _shown, _signed, _tap, _text, on, world  # noqa: F401

LINK = {"type": "file", "payload": {"url": "https://cdn.fbsbx.com/Second.pdf"}}
FUTURE = "2999-01-02T16:59:00+00:00"


def _organizer(db, psid):
    supabase.channel_organizer("messenger", psid)
    db.tables["organizers"][-1]["id"] = f"organizer-{psid}"   # the real ids are texts (uuid)
    return f"organizer-{psid}"


@pytest.fixture
def me(world, monkeypatch):  # noqa: F811
    """A Messenger organizer with contact details. Telegram must never be called. rpc holds each database function call."""
    db, sent = world
    organizer_id = _organizer(db, "psid-1")
    store.update_organizer_contact(organizer_id, {"contact_name": "Dara", "org_name": "Run Club", "phone": "012345678"})
    store.get_or_create_conversation(organizer_id)
    db.tables["bot_answers"] = [{"id": 1, "question": "How long does a review take?", "answer": "About 5 working days.", "other_words": "",
                                 "show_as_button": True, "position": 1, "removed_at": None}]
    db.rpc = []
    monkeypatch.setattr(supabase, "_rpc", lambda name, values: db.rpc.append((name, values)))
    monkeypatch.setattr(telegram, "_api_call", lambda *a, **k: pytest.fail("Telegram was called"))
    monkeypatch.setattr(messenger, "download_file", lambda url: PDF)
    return db, sent, organizer_id


def _request(db, organizer_id, status="offered", offer="open"):
    db.tables["requests"] = [{"id": "r1", "organizer_id": organizer_id, "name": "Fun Run", "status": status, "phone": "012345678"}]
    db.tables["offers"] = [{"id": "o1", "request_id": "r1", "amount": 1500, "includes": "logo", "status": offer, "ends_at": FUTURE}]
    db.tables["settings"][0]["contact_days"] = 3


def _offer(organizer_id):
    return handlers._send_reply_id(organizer_id, None, "Our offer", buttons.offer_keyboard("o1"), request_id="r1", offer_id="o1")


# The path from hello to a request ----------------------------------------------------------

def test_the_menu_is_the_same_as_on_telegram(me):
    db, sent, _ = me
    _text("hello", "1")
    assert sent[-1][2] == messages.HELLO
    assert [b["title"] for b in db.facebook[-1]["quick_replies"]] == [buttons.LABEL_SEND, buttons.LABEL_ASK]
    _tap(db, "Send a proposal")
    assert sent[-1][2] == messages.SEND_PDF.format(max=3) and list(_shown(db)) == ["Back to menu"]
    _tap(db, "Back to menu")
    assert sent[-1][2] == messages.MENU


def test_confirm_and_edit(me, monkeypatch):
    db, sent, organizer_id = me
    _read_done(db, sent, monkeypatch, {**FIELDS, "people": 1200})
    old = db.facebook[-1]["quick_replies"][0]   # not a card: a tap comes as a normal message (D-73)
    assert old["title"] == buttons.LABEL_CONFIRM and list(_shown(db)) == ["Confirm", "Edit"]

    _tap(db, "Edit")
    assert sent[-1][2] == messages.EDIT_WHICH
    assert list(_shown(db)) == ["Event name", "Event type", "City", "Date", "Venue", "People", "Support amount", "Back"]
    _tap(db, "People")
    _text("900", "e1")
    assert "900 people" in sent[-1][2]

    count = len(sent)
    messenger_flow.handle({"sender": {"id": "psid-1"}, "postback": {"mid": "x", "payload": old["payload"]}})
    assert db.rpc == [] and len(sent) == count + 1   # Confirm on the old summary sends nothing to Grab, and shows the newest
    assert sent[-1][2].startswith(messages.OLD_SUMMARY) and "900 people" in sent[-1][2]
    _tap(db, "Confirm")
    assert db.rpc == [("confirm_channel_draft", {"p_draft": "d1", "p_organizer": organizer_id})]
    assert sent[-1][2] == messages.RECEIVED.format(event="Phnom Penh Fun Run")


def test_a_second_pdf_can_wait_or_replace(me, monkeypatch):
    db, sent, _ = me
    _read_done(db, sent, monkeypatch, {**FIELDS, "people": 1200})
    messenger_flow.handle(_event(mid="p2", attachments=[LINK]))
    assert sent[-1][2].startswith(messages.ANOTHER_PROPOSAL)
    assert list(_shown(db)) == ["Yes, do it next", "1. No, replace the…", "Cancel"] and sent[-1][2].endswith("1. No, replace the first one")
    _tap(db, "Yes, do it next")
    assert messages.DO_NEXT in [t for _, _, t in sent] and [f["file_name"] for f in db.tables["proposal_files"]] == ["a.pdf", "Second.pdf"]


def test_questions(me):
    db, sent, _ = me
    _text("hello", "1")
    _tap(db, "Ask a question")
    assert sent[-1][2] == f"{messages.ASK_WHAT}\n\n1. How long does a review take?"
    _tap(db, "1. How long does a…")
    assert sent[-1][2] == "About 5 working days." and list(_shown(db)) == ["Ask another", "Ask Grab", "Back to menu"]
    _tap(db, "Ask Grab")
    assert sent[-1][2] == messages.ASK_TEAM
    _text("Can we use your logo?", "2")
    assert sent[-1][2] == messages.TEAM_WILL_REPLY and [m["body"] for m in db.tables["messages"] if m["needs_reply"]] == ["Can we use your logo?"]


# Offers and questions from staff -------------------------------------------------------------

def test_accept(me):
    db, sent, organizer_id = me
    _request(db, organizer_id)
    _offer(organizer_id)
    assert sent[-1][2] == "Our offer" and list(_shown(db)) == ["Accept", "Counter", "Decline"]   # no "reply here" text, as for email
    _tap(db, "Accept")
    assert db.rpc == [("accept_offer", {"p_offer": "o1", "p_chat": None, "p_organizer": organizer_id})]
    assert messages.CONTACT_SOON.format(days=3, phone="012345678") in sent[-1][2]


def test_decline_asks_first(me):
    db, sent, organizer_id = me
    _request(db, organizer_id)
    _offer(organizer_id)
    _tap(db, "Decline")
    assert db.rpc == [] and list(_shown(db)) == ["Suggest a change", "Keep the offer", "Yes, decline"]
    _tap(db, "Yes, decline")
    assert db.rpc[0][0] == "decline_offer" and sent[-1][2] == messages.OFFER_DECLINED


def test_counter(me):
    db, sent, organizer_id = me
    _request(db, organizer_id)
    _offer(organizer_id)
    _tap(db, "Counter")
    assert sent[-1][2] == messages.COUNTER_ASK
    _text("$2,000, two booths", "c1")
    assert list(_shown(db)) == ["Confirm", "Edit", "Keep the offer"] and db.rpc == []
    _tap(db, "Confirm")
    assert db.rpc == [("counter_offer", {"p_offer": "o1", "p_chat": None, "p_organizer": organizer_id, "p_amount": 2000, "p_includes": "two booths"})]
    assert sent[-1][2] == messages.COUNTER_SENT


@pytest.mark.parametrize("data", ["offer:accept:o1", "offer:decline:o1", "offer:counter:o1", "offer:yes:o1", "offer:keep:o1", "counter:ok:o1",
                                  "counter:edit:o1", "info:answer:5", "req:interested:r1"])
def test_nobody_can_answer_for_another_messenger_organizer(me, monkeypatch, data):
    """Both have an empty Telegram chat id, so the organizer id is what must be checked."""
    db, sent, _ = me
    other = _organizer(db, "psid-2")
    _request(db, other)
    db.tables["info_requests"] = [{"id": 5, "request_id": "r1", "question": "Who?", "answered_at": None}]

    def not_theirs(name, values):
        assert values["p_organizer"] != other
        raise supabase.RuleError("not_found")   # what the database says, see db/tests/flow.mjs
    monkeypatch.setattr(supabase, "_rpc", not_theirs)
    messenger_flow.handle({"sender": {"id": "psid-1"}, "postback": {"mid": "x", "payload": f"1|{data}"}})
    assert sent[-1][2] in (messages.OFFER_CLOSED, messages.ANSWER_NOT_NEEDED, messages.NO_PROPOSALS)
    assert "Fun Run" not in sent[-1][2]


def test_a_late_tap_on_a_closed_offer(me):
    db, sent, organizer_id = me
    _request(db, organizer_id, status="expired", offer="ended")
    _offer(organizer_id)
    _tap(db, "Counter")
    assert sent[-1][2] == messages.OFFER_CLOSED and db.rpc == []


def test_answer_a_question_from_staff(me):
    db, sent, organizer_id = me
    _request(db, organizer_id, status="info")
    db.tables["info_requests"] = [{"id": 5, "request_id": "r1", "question": "Who comes?", "answered_at": None}]
    handlers._send_reply_id(organizer_id, None, "Who comes?", buttons.answer_keyboard(5), request_id="r1")
    _tap(db, "Answer")
    assert sent[-1][2] == messages.ANSWER_ASK
    _text("Students?", "a1")   # also with a "?", it is the answer
    assert db.rpc == [("answer_info", {"p_info": 5, "p_chat": None, "p_organizer": organizer_id, "p_text": "Students?"})]
    assert sent[-1][2] == messages.ANSWER_RECEIVED


def test_still_interested(me):
    db, sent, organizer_id = me
    _request(db, organizer_id, status="expired", offer="ended")
    handlers._send_reply_id(organizer_id, None, "Ended", buttons.offer_ended_keyboard("r1"), request_id="r1")
    _tap(db, "I’m still interested")
    assert db.rpc == [("still_interested", {"p_request": "r1", "p_chat": None, "p_organizer": organizer_id})]
    assert sent[-1][2] == messages.TEAM_WILL_REPLY


def test_the_job_that_sends_an_offer_again_keeps_the_buttons(me, monkeypatch):
    db, _, organizer_id = me
    store.save_message(organizer_id=organizer_id, sender="bot", body="Our offer", delivery="waiting", offer_id="o1")
    db.tables["messages"][-1]["created_at"] = "2026-01-01T00:00:00+00:00"
    monkeypatch.setattr(supabase, "offer_delivered", lambda offer_id: None)
    jobs.send_message({"message_id": db.tables["messages"][-1]["id"]})
    assert list(_shown(db)) == ["Accept", "Counter", "Decline"]


# What Facebook accepts -----------------------------------------------------------------------

EVERY_KEYBOARD = [
    buttons.menu_keyboard(True, has_open_draft=True), buttons.menu_keyboard(True, next_file={"file_name": "A very long file name for this event.pdf"}, queued_count=2),
    buttons.next_file_keyboard("Fun Run.pdf", 1), buttons.another_proposal_keyboard(), buttons.back_to_menu_keyboard(), buttons.send_proposal_keyboard(),
    buttons.upload_another_keyboard(), buttons.summary_keyboard("d1"), buttons.edit_fields_keyboard([]),
    buttons.edit_fields_keyboard([{"name": f"Platinum package {i}"} for i in range(9)]), buttons.offer_keyboard("o1"), buttons.decline_confirm_keyboard("o1"),
    buttons.counter_check_keyboard("o1"), buttons.keep_offer_keyboard("o1"), buttons.answer_keyboard(1), buttons.offer_ended_keyboard("r1"),
    buttons.team_busy_keyboard(), buttons.faq_keyboard([{"id": i, "question": "What kind of events do you like to support?"} for i in range(4)]),
    buttons.after_faq_keyboard(), buttons.ask_grab_keyboard(1, 2), buttons.which_event_keyboard([{"id": "r1", "name": "Phnom Penh Half Marathon 2027"}]),
]


@pytest.mark.parametrize("text", ["Short text", "Line of text\n" * 60, "word " * 700])
@pytest.mark.parametrize("keyboard", EVERY_KEYBOARD)
def test_every_keyboard_fits_facebooks_limits(world, keyboard, text):  # noqa: F811
    db, _ = world
    outbox.deliver({"channel": "messenger", "fb_psid": "psid-1"}, text, keyboard, 12)
    payloads, words = [], ""
    for message in db.facebook:
        card = message.get("attachment", {}).get("payload")
        shown = card["buttons"] if card else message.get("quick_replies", [])
        body = card["text"] if card else message["text"]
        assert 0 < len(body) <= (640 if card else 2000) and len(shown) <= (3 if card else 13)
        assert all(0 < messenger._size(b["title"]) <= 20 for b in shown)
        payloads += [b["payload"] for b in shown]
        words += " " + body
    wanted = [b for row in keyboard for b in row]
    assert payloads == [f"12|{b['callback_data']}" for b in wanted]   # every button, in the same order
    titles = " ".join(b["title"] for m in db.facebook for b in (m.get("quick_replies") or m.get("attachment", {}).get("payload", {}).get("buttons", [])))
    for b in wanted:   # the whole label can be read, on the button or in the text
        assert b["text"].lstrip("▶️📄📋💭💬↩✅✏❌✍ ") in titles + words
    assert "".join(text.split()) in "".join(words.split())


def test_the_webhook_takes_a_tap_once(me, monkeypatch):
    db, sent, _ = me
    seen = set()
    monkeypatch.setattr(supabase, "save_channel_update", lambda channel, mid: mid not in seen and not seen.add(mid))
    tap = {"sender": {"id": "psid-1"}, "postback": {"mid": "tap-1", "title": "Menu", "payload": "1|menu:home"}}
    raw, headers = _signed({"object": "page", "entry": [{"messaging": [tap, tap]}]})
    assert _client().post("/api/v1/webhooks/messenger", content=raw, headers=headers).status_code == 200
    assert [t for _, _, t in sent] == [messages.MENU]


@pytest.mark.parametrize("payload", ["", "GET_STARTED", "x|", "99|nothing:here", None])
def test_an_unknown_tap_shows_the_menu(me, payload):
    _, sent, _ = me
    messenger_flow.handle({"sender": {"id": "psid-1"}, "postback": {"mid": "x", "payload": payload}})
    assert sent[-1][2] == messages.MENU


@pytest.mark.parametrize("kind, text", [("audio", messages.NO_VOICE), ("image", messages.NOT_PDF), ("location", messages.TEXT_OR_PDF)])
def test_other_things_they_send(me, kind, text):
    _, sent, _ = me
    messenger_flow.handle(_event(attachments=[{"type": kind, "payload": {"url": "https://scontent.fbcdn.net/a"}}]))
    assert sent[-1][2] == text


# The name ------------------------------------------------------------------------------------

def test_the_facebook_name_is_saved_but_is_not_the_contact_name(world, monkeypatch):  # noqa: F811
    db, sent = world
    _text("hello", "1")
    organizer = db.tables["organizers"][0]
    assert organizer["channel_name"] == "Dara On Facebook" and not organizer.get("contact_name")
    _tap(db, "Send a proposal")
    assert sent[-1][2] == messages.SEND_PDF.format(max=3)
    _read_done(db, sent, monkeypatch, {**FIELDS, "people": 1200})
    assert sent[-1][2] == messages.CONTACT   # after the PDF, the bot still asks who we should call


def test_no_name_from_facebook_is_no_problem(world, monkeypatch):  # noqa: F811
    db, sent = world
    monkeypatch.setattr(messenger, "get_name", lambda psid: "")
    _text("hello", "1")
    assert sent[-1][2] == messages.HELLO and not db.tables["organizers"][0].get("channel_name")


def test_a_failed_read_offers_another_file(me, monkeypatch):
    db, sent, _ = me
    messenger_flow.handle(_event(mid="p", attachments=[LINK]))
    db.tables["proposal_files"][0]["state"] = "failed"
    after_read.after_read(db.tables["proposal_files"][0]["id"])
    assert sent[-1][2] == messages.CANT_READ and list(_shown(db)) == ["Upload another file", "Back to menu"]


# The portal ----------------------------------------------------------------------------------

def test_staff_see_the_words_of_every_button():
    for keyboard in EVERY_KEYBOARD:
        for b in (b for row in keyboard for b in row):
            assert buttons.tapped_label(b["callback_data"]) != "Button" and ":" not in buttons.tapped_label(b["callback_data"])
    assert buttons.tapped_label("draft:edit_back") == buttons.LABEL_BACK and buttons.tapped_label("draft:edit:d1") == buttons.LABEL_EDIT
    assert buttons.tapped_label("old:code") == "Button"


def test_the_portal_shows_the_facebook_name_until_there_is_a_contact_name(world, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    from app.main import app
    db, _ = world
    organizer_id = "00000000-0000-0000-0000-00000000000a"
    _organizer(db, "psid-1")
    db.tables["organizers"][-1].update(id=organizer_id, tg_chat_id=None, contact_name=None)
    store.get_or_create_conversation(organizer_id)["archived_at"] = None
    db.tables["conversations"][-1]["archived_at"] = None
    _text("hello", "1")
    _tap(db, "Ask a question")
    monkeypatch.setattr(supabase, "user_id_from_token", lambda t: "s1")
    monkeypatch.setattr(supabase, "get_staff", lambda _: {"user_id": "s1", "display_name": "Dara", "role": "reviewer", "disabled_at": None})
    for m in db.tables["messages"]:
        m.update(created_at="2026-12-28", **{k: m.get(k) for k in ("staff_id", "delivery", "kind")})
    web, auth = TestClient(app), {"Authorization": "Bearer good"}
    names = lambda: ({c["name"] for c in web.get("/api/v1/conversations", headers=auth).json()},  # noqa: E731
                     {m["who"] for m in web.get(f"/api/v1/conversations/{organizer_id}/messages", headers=auth).json() if m["sender"] == "organizer"})
    assert names() == ({"Dara On Facebook"}, {"Dara On Facebook"})
    bodies = [m["body"] for m in web.get(f"/api/v1/conversations/{organizer_id}/messages", headers=auth).json()]
    assert buttons.LABEL_ASK in bodies and "menu:ask" not in bodies
    db.tables["organizers"][-1]["contact_name"] = "Dara Sok"
    assert names() == ({"Dara Sok"}, {"Dara Sok"})


# Casual messages (D-70) ------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["Wassup", "wassup bro!", "What’s up?", "whats up", "sup", "Yo", "Hiii 👋", "heyyy", "Hey there", "Hello Grab team, how are you?",
                                  "how are you", "Good day sir", "good morning", "Susdey bong"])
def test_a_casual_hello_opens_the_menu(me, text):
    db, sent, _ = me
    _text(text, "1")
    assert sent[-1][2] == messages.HELLO and "Send a proposal" in _shown(db)


@pytest.mark.parametrize("text", ["hi, what is the budget", "Yoga festival", "what's up with my request", "Hello Kitty Run", "morning run 900 people", "support", "how are you choosing events"])
def test_these_are_not_only_a_hello(text):
    from app.bot import parse_answers
    assert not parse_answers.is_greeting(text)


@pytest.mark.parametrize("text", ["Thx!", "ok thanks 🙏", "Thank you so much"])
def test_a_thank_you(me, text):
    _, sent, _ = me
    _text(text, "1")
    assert sent[-1][2] == messages.YOU_WELCOME


@pytest.mark.parametrize("label, ids, reply, waits", [
    ("answered", [1], "About 5 working days.", False), ("about_bot", [], messages.WHO, False),
    ("unknown", [], messages.CHANNEL_SEND_PDF.format(max=3), False)])
def test_a_text_without_a_question_mark_is_understood(me, monkeypatch, label, ids, reply, waits):
    db, sent, _ = me
    monkeypatch.setattr("app.ai.gateway.ready", lambda: True)
    monkeypatch.setattr("app.bot.faq_flow.pick_answer", lambda text, answers: (label, ids))
    _text("I want to know the review time", "1")
    assert sent[-1][2] == reply and any(m.get("needs_reply") for m in db.tables["messages"]) is waits


def test_too_many_messages_in_a_minute(me):
    from app.config import settings
    db, sent, _ = me
    most = settings().organizer_messages_per_minute
    for n in range(most + 3):
        _text("hello", str(n))
    assert len(sent) == most + 1 and sent[-1][2] == messages.TOO_FAST   # said once, then quiet


# "I want to send my pdf" (D-71) ------------------------------------------------------------

@pytest.mark.parametrize("text, which", [
    ("Hello I want to send my pdf", "first"), ("i want to upload pdf", "first"), ("Can I send my proposal?", "first"), ("send pdf", "first"),
    ("How do I submit a proposal?", "first"), ("upload my event proposal pls 🙏", "first"), ("I have a proposal", "first"),
    ("I’d like to share our sponsorship proposal with", None), ("where can i upload the file", "first"),
    ("I want to send another proposal", "another"), ("can we upload a new pdf?", "another"),
    ("Can I send a Word file?", None), ("What file can I send?", None), ("How many proposals can I send?", None), ("pdf", None),
    ("Can I send 2 proposals?", None), ("Did you get my pdf?", None), ("I don't want to send my pdf", None), ("Can you send me a pdf", None),
    ("I sent my proposal last week", None), ("I want to know which events you support", None), ("the proposal", None)])
def test_who_wants_to_send_a_pdf(text, which):
    from app.bot import parse_answers
    assert parse_answers.wants_to_send_pdf(text) == which


@pytest.mark.parametrize("contact", [True, False])
def test_asking_to_send_a_pdf_works_after_a_staff_message(me, contact):
    db, sent, organizer_id = me
    if not contact:
        store.update_organizer_contact(organizer_id, {"contact_name": None, "org_name": None, "phone": None})
    db.tables["conversations"][0]["quiet_until"] = FUTURE
    _text("Hello I want to send my pdf", "1")
    assert sent[-1][2] == messages.SEND_PDF.format(max=3)
    assert not any(m.get("needs_reply") for m in db.tables["messages"])
    messenger_flow.handle(_event(mid="f1", attachments=[LINK]))   # and then the PDF is taken
    assert sent[-1][2] == messages.READING
    _text("i want to upload my pdf", "2")
    assert sent[-1][2] == messages.ALREADY_READING


def test_other_texts_after_a_staff_message_still_go_to_staff(me):
    db, sent, _ = me
    db.tables["conversations"][0]["quiet_until"] = FUTURE
    _text("Can you call me tomorrow?", "1")
    assert sent == [] and db.tables["messages"][-1]["needs_reply"]


def test_a_pdf_that_waits_for_confirm(me, monkeypatch):
    db, sent, _ = me
    _read_done(db, sent, monkeypatch, {**FIELDS, "people": 1200})
    _text("I want to send my pdf", "1")
    assert sent[-2][2] == messages.ALREADY_DRAFT and list(_shown(db)) == ["Confirm", "Edit"]


def test_a_request_that_is_with_our_team(me):
    db, sent, organizer_id = me
    _request(db, organizer_id, status="submitted")
    _text("I want to send my pdf", "1")
    assert sent[-1][2].startswith("You already sent Fun Run.\nStatus: With our team for review.")
    assert list(_shown(db)) == ["Upload another file", "My proposals", "Back to menu"]
    _tap(db, "Upload another file")
    assert sent[-1][2] == messages.SEND_PDF.format(max=3)
    _text("I want to send another proposal", "2")
    assert sent[-1][2] == messages.SEND_PDF.format(max=3)


@pytest.mark.parametrize("status, taken", [("submitted", False), ("approved", False), ("declined", True), ("closed", True)])
def test_the_same_pdf_again(me, status, taken):
    import hashlib
    db, sent, organizer_id = me
    _request(db, organizer_id, status=status)
    db.tables["requests"][0]["file_id"] = "f0"
    db.tables["proposal_files"] = [{"id": "f0", "organizer_id": organizer_id, "sha256": hashlib.sha256(PDF).hexdigest(), "state": "read",
                                    "created_at": "2026-01-01T00:00:00+00:00"}]
    messenger_flow.handle(_event(mid="f1", attachments=[LINK]))
    assert (sent[-1][2] == messages.READING) is taken and (len(db.tables["proposal_files"]) == 2) is taken
    if not taken:
        assert sent[-1][2].startswith("You already sent Fun Run.")


def test_the_same_pdf_of_another_organizer_is_taken(me):
    import hashlib
    db, sent, _ = me
    _request(db, "organizer-other", status="submitted")
    db.tables["requests"][0]["file_id"] = "f0"
    db.tables["proposal_files"] = [{"id": "f0", "organizer_id": "organizer-other", "sha256": hashlib.sha256(PDF).hexdigest(), "state": "read",
                                    "created_at": "2026-01-01T00:00:00+00:00"}]
    messenger_flow.handle(_event(mid="f1", attachments=[LINK]))
    assert sent[-1][2] == messages.READING


def test_a_tap_on_a_summary_that_was_sent_already(me, monkeypatch):
    db, sent, organizer_id = me
    _read_done(db, sent, monkeypatch, {**FIELDS, "people": 1200})
    confirm, edit = db.facebook[-1]["quick_replies"]
    db.tables["drafts"][0]["status"] = "submitted"
    _request(db, organizer_id, status="submitted")
    for button in (confirm, edit):
        messenger_flow.handle({"sender": {"id": "psid-1"}, "postback": {"mid": "x", "payload": button["payload"]}})
        assert "Fun Run" in sent[-1][2] and "With our team for review" in sent[-1][2]
    assert db.rpc == []


def test_typing_yes_sends_the_newest_one(me, monkeypatch):
    db, sent, organizer_id = me
    _read_done(db, sent, monkeypatch, {**FIELDS, "people": 1200})
    _text("maybe", "1")   # a second summary
    _text("YES", "2")
    assert db.rpc == [("confirm_channel_draft", {"p_draft": "d1", "p_organizer": organizer_id})]


@pytest.mark.parametrize("typed", ["confirm", "/confirm", "Confirm!", "/Confrim", "yes"])
def test_typing_confirm_sends_it(me, monkeypatch, typed):
    db, sent, organizer_id = me
    _read_done(db, sent, monkeypatch, {**FIELDS, "people": 1200})
    _text(typed, "1")
    assert db.rpc == [("confirm_channel_draft", {"p_draft": "d1", "p_organizer": organizer_id})]
