"""Facebook Messenger and email intake (D-66). Fake payloads only, nothing calls Meta or a mail server."""
from email.message import EmailMessage
import hashlib
import hmac
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.bot import after_read, messages, store
from app.channels import email_flow, messenger_flow
from app.config import settings
from app.services import jobs, mailbox, messenger, storage, supabase
from tests.fakedb import FakeDB

PDF = b"%PDF-1.7 made-up proposal"
APP_SECRET = "test-app-secret"


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("MESSENGER_VERIFY_TOKEN", "verify-me")
    monkeypatch.setenv("MESSENGER_APP_SECRET", APP_SECRET)
    monkeypatch.setenv("MESSENGER_PAGE_TOKEN", "page-token")
    monkeypatch.setenv("EMAIL_ADDRESS", "proposals@example.com")
    monkeypatch.setenv("EMAIL_PASSWORD", "app-password")
    settings.cache_clear()
    yield
    settings.cache_clear()
    messenger._transport = None


@pytest.fixture
def world(monkeypatch, on):
    """A fake database, R2, Facebook and mailbox. sent holds (channel, to, text), db.facebook the exact messages."""
    db = FakeDB(settings=[{"id": 1, "max_proposals_per_day": 3, "max_wrong_files_per_day": 3}])
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(store, "db", lambda: db)
    monkeypatch.setattr(supabase, "db", lambda: db)
    monkeypatch.setattr(supabase, "files_today", lambda organizer_id: {"proposals": 0, "wrong": 0})
    monkeypatch.setattr(storage, "save_pdf", lambda organizer_id, file_id, data: f"proposals/{organizer_id}/{file_id}.pdf")
    db.facebook = []

    def facebook(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"name": "Dara On Facebook"})
        body = json.loads(request.content)
        db.facebook.append(body["message"])
        text = body["message"].get("text") or body["message"]["attachment"]["payload"]["text"]
        sent.append(("messenger", body["recipient"]["id"], text))
        return httpx.Response(200, json={"message_id": "m1"})
    messenger._transport = httpx.MockTransport(facebook)
    save = store.save_message

    def save_like_postgres(**fields):
        row = save(**fields)
        db.tables["messages"][-1].setdefault("needs_reply", False)   # the real table does this by itself
        return row
    monkeypatch.setattr(store, "save_message", save_like_postgres)
    monkeypatch.setattr(mailbox, "send", lambda to, subject, text, in_reply_to=None: sent.append(("email", to, text)) or "<x@y>")
    return db, sent


def _client():
    from app.main import app

    return TestClient(app)


def _signed(body: dict) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}


def _event(psid="psid-1", mid="mid-1", text=None, attachments=None, echo=False) -> dict:
    message = {"mid": mid}
    if text is not None:
        message["text"] = text
    if attachments is not None:
        message["attachments"] = attachments
    if echo:
        message["is_echo"] = True
    return {"sender": {"id": psid}, "recipient": {"id": "page-1"}, "message": message}


# Messenger webhook -----------------------------------------------------------------------

def test_verify_returns_challenge_only_with_right_token(on):
    c = _client()
    ok = c.get("/api/v1/webhooks/messenger", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    bad = c.get("/api/v1/webhooks/messenger", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"})
    assert bad.status_code == 403


def test_verify_is_closed_when_messenger_is_off():
    settings.cache_clear()
    r = _client().get("/api/v1/webhooks/messenger", params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"})
    assert r.status_code == 403


def test_receive_needs_meta_signature(on):
    raw, headers = _signed({"object": "page", "entry": []})
    headers["X-Hub-Signature-256"] = "sha256=" + "0" * 64
    assert _client().post("/api/v1/webhooks/messenger", content=raw, headers=headers).status_code == 403


def test_receive_hands_each_new_message_to_the_flow_once(on, monkeypatch):
    seen_ids, handled = set(), []
    monkeypatch.setattr(supabase, "save_channel_update", lambda ch, ext: (ch, ext) not in seen_ids and not seen_ids.add((ch, ext)))
    monkeypatch.setattr(messenger_flow, "handle", lambda event: handled.append(event["message"]["mid"]))
    body = {"object": "page", "entry": [{"messaging": [_event(mid="a"), _event(mid="a"), {"sender": {"id": "x"}, "read": {}}]}]}
    raw, headers = _signed(body)
    r = _client().post("/api/v1/webhooks/messenger", content=raw, headers=headers)
    assert r.status_code == 200
    assert handled == ["a"]  # the copy and the read receipt are skipped


# Messenger flow ---------------------------------------------------------------------------

def test_messenger_pdf_is_saved_queued_and_answered(world, monkeypatch):
    db, sent = world
    monkeypatch.setattr(messenger, "download_file", lambda url: PDF)
    messenger_flow.handle(_event(attachments=[{"type": "file", "payload": {"url": "https://cdn.fbsbx.com/v/t59/Fun_Run.pdf?x=1"}}]))

    organizer = db.tables["organizers"][0]
    assert organizer["channel"] == "messenger" and organizer["fb_psid"] == "psid-1"
    file_row = db.tables["proposal_files"][0]
    assert file_row["file_name"] == "Fun_Run.pdf" and file_row["state"] == "waiting"
    assert db.tables["processing_jobs"][0]["kind"] == "read_proposal"
    assert sent == [("messenger", "psid-1", messages.READING)]
    bot = [m for m in db.tables["messages"] if m["sender"] == "bot"]
    assert bot[-1]["delivery"] == "sent"


def test_messenger_second_pdf_waits_for_the_first(world, monkeypatch):
    db, sent = world
    monkeypatch.setattr(messenger, "download_file", lambda url: PDF)
    file = {"type": "file", "payload": {"url": "https://cdn.fbsbx.com/a.pdf"}}
    messenger_flow.handle(_event(mid="1", attachments=[file]))
    messenger_flow.handle(_event(mid="2", attachments=[file]))
    assert len(db.tables["proposal_files"]) == 1
    assert sent[-1][2] == messages.STILL_READING


def test_messenger_text_asks_for_the_pdf(world):
    db, sent = world
    messenger_flow.handle(_event(text="Hi, can Grab sponsor us?"))
    assert sent == [("messenger", "psid-1", messages.CHANNEL_SEND_PDF.format(max=3))]
    assert db.tables["messages"][0]["sender"] == "organizer"


def test_messenger_photo_is_not_a_pdf(world):
    _, sent = world
    messenger_flow.handle(_event(attachments=[{"type": "image", "payload": {"url": "https://scontent.fbcdn.net/a.jpg"}}]))
    assert sent[-1][2] == messages.NOT_PDF


def test_messenger_fake_pdf_is_refused(world, monkeypatch):
    _, sent = world
    monkeypatch.setattr(messenger, "download_file", lambda url: b"<html>not a pdf")
    messenger_flow.handle(_event(attachments=[{"type": "file", "payload": {"url": "https://cdn.fbsbx.com/a.pdf"}}]))
    assert sent[-1][2] == messages.NOT_PDF


def test_messenger_echo_of_our_own_reply_is_ignored(world):
    db, sent = world
    messenger_flow.handle(_event(text="Thank you!", echo=True))
    assert sent == [] and "organizers" not in db.tables or db.tables.get("organizers") == []


# Messenger client --------------------------------------------------------------------------

def test_file_links_must_be_on_a_meta_host():
    assert messenger.file_host_ok("https://cdn.fbsbx.com/v/a.pdf")
    assert messenger.file_host_ok("https://scontent.xx.fbcdn.net/a.pdf")
    assert not messenger.file_host_ok("http://cdn.fbsbx.com/a.pdf")
    assert not messenger.file_host_ok("https://fbsbx.com.evil.example/a.pdf")
    assert not messenger.file_host_ok("https://169.254.169.254/latest")


def test_download_does_not_follow_a_redirect_off_meta(on):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example/x"})

    messenger._transport = httpx.MockTransport(handler)
    with pytest.raises(messenger.MessengerError):
        messenger.download_file("https://cdn.fbsbx.com/a.pdf")


def test_download_stops_over_20_mb(on):
    messenger._transport = httpx.MockTransport(lambda r: httpx.Response(200, content=b"%PDF-" + b"0" * (20 * 1024 * 1024)))
    with pytest.raises(messenger.FileTooLargeError):
        messenger.download_file("https://cdn.fbsbx.com/a.pdf")


def test_send_text_puts_the_token_in_a_header_not_the_link(on):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["authorization"], json.loads(request.content)
        return httpx.Response(200, json={"recipient_id": "psid-1", "message_id": "mid.9"})

    messenger._transport = httpx.MockTransport(handler)
    assert messenger.send_text("psid-1", "Hello") == "mid.9"
    assert "page-token" not in seen["url"] and seen["auth"] == "Bearer page-token"
    assert seen["body"] == {"recipient": {"id": "psid-1"}, "messaging_type": "RESPONSE", "message": {"text": "Hello"}}


# Email --------------------------------------------------------------------------------------

def _mail(sender="Dara <Dara@Example.org>", pdfs=(("Fun Run.pdf", PDF),), headers=None, text="Our proposal is attached.") -> bytes:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Message-ID"] = sender, "proposals@example.com", "Proposal", "<abc@example.org>"
    for key, value in (headers or {}).items():
        msg[key] = value
    msg.set_content(text)
    for name, data in pdfs:
        msg.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return msg.as_bytes()


def test_parse_reads_sender_pdf_and_text(on):
    mail = mailbox.parse(_mail())
    assert mail.sender == "dara@example.org" and mail.message_id == "<abc@example.org>"
    assert mail.pdfs == [("Fun Run.pdf", PDF)] and mail.text == "Our proposal is attached."
    assert not mail.automatic and not mail.not_trusted


def test_parse_marks_robots_and_untrusted_senders(on):
    assert mailbox.parse(_mail(headers={"Auto-Submitted": "auto-replied"})).automatic
    assert mailbox.parse(_mail(sender="MAILER-DAEMON@example.org")).automatic
    failed = {"Authentication-Results": "mx.google.com; dkim=fail; spf=softfail"}
    assert mailbox.parse(_mail(headers=failed)).not_trusted
    passed = {"Authentication-Results": "mx.google.com; dkim=pass header.i=@example.org; spf=pass"}
    assert not mailbox.parse(_mail(headers=passed)).not_trusted


@pytest.mark.parametrize("sender", [
    "newsletter@lifecycle.example.com", "news@example.com", "no-reply-billing@example.com", "do_not_reply@example.com",
    "research@newsletter.example.com",
    "info_at_mail_shop_com_x1_ea15@privaterelay.appleid.com"])
def test_newsletters_get_no_chat_and_no_answer(world, sender):
    db, sent = world
    assert email_flow.handle(mailbox.parse(_mail(sender=sender, pdfs=()))) == "skipped"
    assert sent == [] and not db.tables.get("organizers")


def test_bulk_mail_from_a_normal_address_gets_no_answer(world):
    _, sent = world
    assert email_flow.handle(mailbox.parse(_mail(sender="team@example.com", headers={"Feedback-ID": "1:2:3:x"}))) == "skipped"
    assert sent == []


@pytest.mark.parametrize("sender", ["dara@example.org", "info@example.org", "newsom@example.org", "events.team@example.org",
                                    "x7k2p9@privaterelay.appleid.com"])
def test_people_are_not_robots(on, sender):
    assert not mailbox.parse(_mail(sender=sender)).automatic


def test_email_pdf_is_saved_and_answered_in_the_same_thread(world, monkeypatch):
    db, sent = world
    threads = []
    monkeypatch.setattr(mailbox, "send", lambda to, subject, text, in_reply_to=None: threads.append(in_reply_to) or sent.append(("email", to, text)))
    assert email_flow.handle(mailbox.parse(_mail())) == "reading"
    assert db.tables["organizers"][0]["email"] == "dara@example.org"
    assert db.tables["proposal_files"][0]["file_name"] == "Fun Run.pdf"
    assert sent == [("email", "dara@example.org", messages.READING)] and threads == ["<abc@example.org>"]


def test_email_from_an_address_not_on_the_list_is_only_marked_read(world, monkeypatch, caplog):
    db, sent = world
    monkeypatch.setattr(settings(), "email_allowed_senders", "malis@example.org")
    marked = []
    monkeypatch.setattr(mailbox, "fetch_new", lambda since, sender, skip: [(b"7", _mail())])
    monkeypatch.setattr(mailbox, "mark_read", lambda uids: marked.extend(uids))
    with caplog.at_level("WARNING", logger="app.channels.email_flow"):
        assert email_flow.poll() == 1
    assert marked == [b"7"] and sent == []
    assert not any(db.tables.get(name) for name in ("organizers", "messages", "proposal_files", "channel_updates"))
    assert len(caplog.records) == 1 and "dara" not in caplog.text.lower()


@pytest.mark.parametrize("allowed", ["dara@example.org", " Malis@example.org , DARA@example.org ,", "", " , "])
def test_email_from_the_list_or_with_an_empty_list_is_answered(world, monkeypatch, allowed):
    _, sent = world
    monkeypatch.setattr(settings(), "email_allowed_senders", allowed)
    assert email_flow.handle(mailbox.parse(_mail())) == "reading"
    assert sent[-1][2] == messages.READING


def test_a_longer_address_does_not_match_the_list(world, monkeypatch):
    _, sent = world
    monkeypatch.setattr(settings(), "email_allowed_senders", "dara@example.org")
    assert email_flow.handle(mailbox.parse(_mail(sender="xdara@example.org"))) == "not_allowed"
    assert email_flow.handle(mailbox.parse(_mail(sender="dara@example.org.evil.example"))) == "not_allowed"
    assert sent == []


def test_email_seen_twice_is_handled_once(world):
    db, sent = world
    mail = mailbox.parse(_mail())
    email_flow.handle(mail)
    assert email_flow.handle(mail) == "duplicate"
    assert len(db.tables["proposal_files"]) == 1


def test_email_robots_and_untrusted_mail_get_no_answer(world):
    _, sent = world
    assert email_flow.handle(mailbox.parse(_mail(headers={"Precedence": "bulk"}))) == "skipped"
    bad = {"Authentication-Results": "mx.google.com; dkim=fail; spf=fail"}
    assert email_flow.handle(mailbox.parse(_mail(headers=bad))) == "not_trusted"
    assert sent == []


def test_email_with_no_pdf_asks_for_it(world):
    db, sent = world
    assert email_flow.handle(mailbox.parse(_mail(pdfs=()))) == "text"
    assert sent[-1][2] == messages.CHANNEL_SEND_PDF.format(max=3)
    assert db.tables["messages"][0]["body"] == "Our proposal is attached."


def test_poll_marks_every_mail_read_even_if_one_breaks(world, monkeypatch):
    marked = []
    monkeypatch.setattr(mailbox, "fetch_new", lambda since, sender, skip: [(b"1", b"not a mail at all"), (b"2", _mail())])
    monkeypatch.setattr(mailbox, "mark_read", lambda uids: marked.extend(uids))
    assert email_flow.poll() == 2 and marked == [b"1", b"2"]


def test_poll_email_route_needs_the_cron_secret(on, monkeypatch):
    monkeypatch.setattr(email_flow, "poll", lambda: 0)
    c = _client()
    assert c.post("/api/v1/internal/poll-email").status_code == 403
    assert c.post("/api/v1/internal/poll-email", headers={"X-Cron-Secret": "test-cron-secret-1"}).json() == {"ok": True, "mails": 0}


# After the AI read, and staff replies -------------------------------------------------------

FIELDS = {"name": "Phnom Penh Fun Run", "event_type": "Sports", "city": "Phnom Penh", "event_date": "2027-03-14",
          "venue": "Koh Pich", "people": None, "support_amount": 2000, "support_note": "", "packages": []}


def _read_done(db, sent, monkeypatch, fields=None):
    """A Messenger PDF, then the AI read finds a proposal and makes a draft."""
    monkeypatch.setattr(messenger, "download_file", lambda url: PDF)
    messenger_flow.handle(_event(attachments=[{"type": "file", "payload": {"url": "https://cdn.fbsbx.com/a.pdf"}}]))
    file_row = db.tables["proposal_files"][0]
    file_row.update(state="proposal", ai_result={"is_proposal": True})
    db.tables.setdefault("drafts", []).append({"id": "d1", "organizer_id": file_row["organizer_id"], "file_id": file_row["id"],
                                               "fields": dict(fields or FIELDS), "missing": [], "status": "open"})
    after_read.after_read(file_row["id"])
    return file_row["organizer_id"]


def _text(t, mid):
    messenger_flow.handle(_event(mid=mid, text=t))


def _shown(db) -> dict[str, dict]:
    """The buttons of the last message to Messenger: {label: button}."""
    last = db.facebook[-1]
    shown = last.get("quick_replies") or last.get("attachment", {}).get("payload", {}).get("buttons") or []
    return {b["title"].lstrip("▶️📄📋💭💬↩✅✏❌✍ "): b for b in shown}


def _tap(db, label, mid="tap"):
    button = _shown(db)[label]
    if button.get("type") == "postback":
        event = {"sender": {"id": "psid-1"}, "postback": {"mid": mid, "title": button["title"], "payload": button["payload"]}}
    else:
        event = _event(mid=mid, text=button["title"])
        event["message"]["quick_reply"] = {"payload": button["payload"]}
    messenger_flow.handle(event)
    return button


def test_messenger_full_path_to_a_request(world, monkeypatch):
    db, sent = world
    confirmed = []
    monkeypatch.setattr(supabase, "confirm_channel_draft", lambda d, o: confirmed.append((d, o)) or "req-1")
    organizer_id = _read_done(db, sent, monkeypatch)
    after_read.after_read(db.tables["proposal_files"][0]["id"])  # a second call sends nothing
    assert sent[-1][2] == messages.CONTACT

    _text("Dara Sok, Run Club KH, 012 345 678", "c1")
    assert "About how many people will join?" in sent[-1][2]

    _text("1200", "c2")
    assert sent[-1][2].startswith(messages.CHECK_DETAILS)
    assert "1,200 people" in sent[-1][2]

    _text("maybe", "c3")
    assert sent[-1][2].startswith(messages.CHANGE_NOT_CLEAR) and messages.CHECK_DETAILS in sent[-1][2] and confirmed == []  # the summary and its buttons again
    _text("Yes", "c4")
    assert confirmed == [("d1", organizer_id)]
    assert sent[-1][2] == messages.RECEIVED.format(event="Phnom Penh Fun Run")


def test_no_cancels_the_draft(world, monkeypatch):
    db, sent = world
    fields = {**FIELDS, "people": 1200}
    organizer_id = _read_done(db, sent, monkeypatch, fields)
    store.update_organizer_contact(organizer_id, {"contact_name": "Dara", "org_name": "Run Club", "phone": "012345678"})
    _tap(db, "Back to menu", "x0")
    _tap(db, "Continue my proposal", "x1")  # contact is now there, so it shows the summary
    assert sent[-1][2].startswith(messages.CHECK_DETAILS)
    _text("no", "x2")
    assert db.tables["drafts"][0]["status"] == "dropped" and sent[-1][2] == messages.CHANNEL_CANCELLED


def test_new_pdf_waits_while_a_draft_is_open(world, monkeypatch):
    db, sent = world
    _read_done(db, sent, monkeypatch)
    messenger_flow.handle(_event(mid="p2", attachments=[{"type": "file", "payload": {"url": "https://cdn.fbsbx.com/b.pdf"}}]))
    assert sent[-1][2] == messages.CONTACT and len(db.tables["proposal_files"]) == 1


def test_after_a_request_messages_go_to_staff(world):
    db, sent = world
    organizer = supabase.channel_organizer("messenger", "psid-1")
    db.tables.setdefault("requests", []).append({"id": "r1", "organizer_id": organizer["id"]})
    count = len(sent)
    _text("When will you decide?", "q1")
    assert len(sent) == count   # staff answer, the bot is silent (D-76)
    assert db.tables["messages"][0]["needs_reply"] is True


def test_bot_replies_from_other_steps_reach_messenger(world):
    """tell_event and reminders call handlers._send_reply_id with tg_chat_id, which is empty for these organizers."""
    from app.bot import handlers

    db, sent = world
    organizer = supabase.channel_organizer("messenger", "psid-1")
    sent_id = handlers._send_reply_id(organizer["id"], None, "Good news!", [[{"text": "Accept", "callback_data": "x"}]], offer_id="o1")
    assert sent_id == db.tables["messages"][-1]["id"]   # a tap brings this id back
    assert sent == [("messenger", "psid-1", "Good news!")] and db.facebook[0]["quick_replies"][0]["title"] == "Accept"
    assert db.tables["messages"][-1]["delivery"] == "sent"


def test_brevo_sends_in_the_same_thread(on, monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "brevo-key")
    settings.cache_clear()
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["key"], seen["body"] = str(request.url), request.headers["api-key"], json.loads(request.content)
        return httpx.Response(201, json={"messageId": "<new@smtp-relay.mailin.fr>"})

    monkeypatch.setattr(mailbox, "_transport", httpx.MockTransport(handler))
    assert mailbox.send("dara@example.org", "Your proposal", "Hello", in_reply_to="<abc@example.org>") == "<new@smtp-relay.mailin.fr>"
    body = seen["body"]
    assert seen["url"] == mailbox.BREVO_URL and seen["key"] == "brevo-key"
    assert body["sender"]["email"] == "proposals@example.com" and body["to"] == [{"email": "dara@example.org"}]
    assert body["subject"] == "Re: Your proposal" and body["textContent"] == "Hello"
    assert body["headers"]["In-Reply-To"] == "<abc@example.org>" and body["headers"]["References"] == "<abc@example.org>"


def test_brevo_error_is_a_safe_mail_error(on, monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "brevo-key")
    settings.cache_clear()
    monkeypatch.setattr(mailbox, "_transport", httpx.MockTransport(lambda r: httpx.Response(401, json={"message": "Key not found"})))
    with pytest.raises(mailbox.MailError) as error:
        mailbox.send("dara@example.org", "S", "T")
    assert "brevo-key" not in str(error.value)


def test_staff_reply_job_goes_to_email(world):
    db, sent = world
    organizer = supabase.channel_organizer("email", "dara@example.org")
    saved = store.save_message(organizer_id=organizer["id"], sender="bot", body="Our team replied.", delivery="waiting")
    db.tables["messages"][-1]["created_at"] = "2026-01-01T00:00:00+00:00"
    db.tables["messages"][-1].setdefault("offer_id", None)
    jobs.send_message({"message_id": saved["id"]})
    assert sent == [("email", "dara@example.org", "Our team replied.")]
    assert db.tables["messages"][-1]["delivery"] == "sent"


def test_no_busy_message_after_a_request(world):
    from app.bot import reminders

    db, sent = world
    _text("Hi team", "b1")
    organizer = supabase.channel_organizer("messenger", "psid-1")
    db.tables["messages"].append({"id": 900, "organizer_id": organizer["id"], "sender": "organizer", "kind": "message", "body": "Hi",
                                  "needs_reply": True, "handled_at": None})
    count = len(sent)
    db.tables.setdefault("requests", []).append({"id": "r1", "organizer_id": organizer["id"]})
    assert reminders.tell_busy(organizer["id"]) is False and len(sent) == count
    db.tables["requests"].clear()
    assert reminders.tell_busy(organizer["id"]) is True and sent[-1][2] == messages.TEAM_BUSY


def test_a_picture_by_email_after_a_request_goes_to_staff(world, monkeypatch, on):
    db, _ = world
    replies = []
    monkeypatch.setattr(mailbox, "send", lambda to, subject, text, in_reply_to=None: replies.append(text) or "<x@y>")
    organizer = supabase.channel_organizer("email", "dara@example.org")
    db.tables.setdefault("requests", []).append({"id": "r1", "organizer_id": organizer["id"], "status": "submitted"})
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Message-ID"] = "dara@example.org", "proposals@example.com", "Re: Proposal", "<p1@example.org>"
    msg.add_attachment(b"x", maintype="image", subtype="png", filename="map.png")
    email_flow.handle(mailbox.parse(msg.as_bytes()))
    assert replies == [] and [(m["body"], m["needs_reply"]) for m in db.tables["messages"]] == [("[file]", True)]
