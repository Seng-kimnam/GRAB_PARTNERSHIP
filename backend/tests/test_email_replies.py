"""Answers by email. A real reply also holds our older mail, a signature and sometimes a logo (D-66). Nothing sends a mail."""
from email.message import EmailMessage

import pytest

from app.bot import after_read, messages, store
from app.channels import email_flow
from app.services import mailbox, supabase
from tests.test_channels import FIELDS, PDF, _mail, on, world  # noqa: F401

ME = "dara@example.org"
OLD = "Please check your details.\n1. About how many people will join?\n\nReply YES to send it to Grab, or NO to cancel it."
QUOTED = "\n".join(f"> {line}" for line in OLD.split("\n"))
APPS = {
    "gmail": "{}\n\nOn Mon, 28 Dec 2026 at 13:05, Event Partner <proposals@example.com>\nwrote:\n\n" + QUOTED,
    "gmail phone": "{}\r\n\r\nOn Mon, Dec 28, 2026, 1:05 PM Event Partner <proposals@example.com> wrote:\r\n\r\n" + QUOTED,
    "iphone": "{}\n\nSent from my iPhone\n\n> On 28 Dec 2026, at 13:05, Event Partner <proposals@example.com> wrote:\n> \n" + QUOTED,
    "outlook": "{}\n\nGet Outlook for iOS\n________________________________\nFrom: Event Partner <proposals@example.com>\n"
               "Sent: Monday, 28 December 2026 13:05\nTo: Dara\nSubject: Re: Proposal\n\n" + OLD,
    "old outlook": "{}\n\n-----Original Message-----\nFrom: Event Partner\n\n" + OLD,
    "khmer gmail": "{}\n\nនៅថ្ងៃ ចន្ទ 28 ធ្នូ 2026 Event Partner <proposals@example.com>\nបានសរសេរ៖\n\n" + QUOTED,
}


def _reply(text="", html=None, files=(), subject="Re: Proposal", mid="<r1@example.org>"):
    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = f"Dara <{ME}>", subject, mid
    if html is None:
        msg.set_content(text)
    else:
        msg.set_content(html, subtype="html")
    for maintype, subtype, name, inline in files:
        msg.add_attachment(b"data", maintype=maintype, subtype=subtype, filename=name, disposition="inline" if inline else "attachment",
                           cid="<logo>" if inline else None)
    return mailbox.parse(msg.as_bytes())


@pytest.fixture
def mail(world, monkeypatch):  # noqa: F811
    """An emailed PDF without people and support amount, after the AI read. sent holds (subject, reply to, text)."""
    db, _ = world
    sent, confirmed = [], []
    monkeypatch.setattr(mailbox, "send", lambda to, subject, text, in_reply_to=None: sent.append((subject, in_reply_to, text)) or "<x@y>")
    monkeypatch.setattr(supabase, "confirm_channel_draft", lambda d, o: confirmed.append(d) or "req-1")
    organizer_id = supabase.channel_organizer("email", ME)["id"]
    store.update_organizer_contact(organizer_id, {"contact_name": "Dara Sok", "org_name": "Run Club", "phone": "012345678"})
    email_flow.handle(mailbox.parse(_mail()))
    file_row = db.tables["proposal_files"][0]
    file_row.update(state="proposal", ai_result={"is_proposal": True})
    db.tables["drafts"] = [{"id": "d1", "organizer_id": organizer_id, "file_id": file_row["id"], "status": "open", "missing": [],
                            "fields": {**FIELDS, "support_amount": None}}]
    after_read.after_read(file_row["id"])
    after_read.after_read(file_row["id"])
    return db, sent, confirmed


def test_one_mail_lists_exactly_what_is_missing(mail):
    _, sent, _ = mail
    assert len(sent) == 2 and sent[0][2] == messages.READING   # then one mail for both details, also when the step runs twice
    asked = [line for line in sent[1][2].split("\n") if line[:2] in ("1.", "2.", "3.")]
    assert len(asked) == 2 and "people" in asked[0]


@pytest.mark.parametrize("app", APPS)
def test_the_whole_path_in_every_mail_app(mail, app):
    db, sent, confirmed = mail
    email_flow.handle(_reply(APPS[app].format("Hello,\n\n1. 1500\n2. $2,000\n\nBest regards,\nDara Sok\n012 345 678")))
    assert len(sent) == 3 and sent[2][2].startswith(messages.CHECK_DETAILS) and sent[2][2].endswith(messages.CHANNEL_CONFIRM)
    assert "1,500 people" in sent[2][2] and "$2,000" in sent[2][2] and confirmed == []
    email_flow.handle(_reply(APPS[app].format("YES\n\nDara"), mid="<r2@example.org>"))
    assert confirmed == ["d1"] and len(sent) == 4 and sent[3][2] == messages.RECEIVED.format(event="Phnom Penh Fun Run")


def test_one_answer_asks_only_for_the_other(mail):
    _, sent, _ = mail
    email_flow.handle(_reply(APPS["gmail"].format("1. 1500")))
    assert len(sent) == 3 and "people" not in sent[2][2].lower() and "1. " in sent[2][2] and "2. " not in sent[2][2]


def test_our_older_mail_is_never_the_answer(mail):
    _, sent, confirmed = mail
    email_flow.handle(_reply(APPS["gmail"].format("1. 1500\n2. $2,000")))
    email_flow.handle(_reply(APPS["gmail"].format("Please wait, the date will change"), mid="<r2@example.org>"))
    email_flow.handle(_reply(APPS["gmail"].format("YES\nbut change the venue"), mid="<r3@example.org>"))
    email_flow.handle(_reply("\n" + QUOTED, mid="<r4@example.org>"))
    assert confirmed == [] and sent[-1][2] == messages.CHANNEL_YES_OR_NO


def test_an_html_mail(mail):
    _, sent, _ = mail
    email_flow.handle(_reply(html="<html><head><style>p{}</style></head><body><p>Hi,</p><ol><li>1500</li><li>$2,000</li></ol>"
                                  f"<div class='gmail_quote'>On Mon wrote:<blockquote>{OLD}</blockquote></div></body></html>"))
    assert "1,500 people" in sent[-1][2]


def test_a_logo_in_the_signature_is_not_a_file(mail):
    _, sent, _ = mail
    email_flow.handle(_reply("1. 1500\n2. $2,000", files=[("image", "png", "logo.png", True)]))
    assert "1,500 people" in sent[-1][2]


def test_an_answer_with_a_word_file_is_still_an_answer(mail):
    db, sent, _ = mail
    email_flow.handle(_reply("1. 1500\n2. $2,000", files=[("application", "msword", "plan.doc", False)]))
    assert "1,500 people" in sent[-1][2] and [m["body"] for m in db.tables["messages"]][-2] == "1. 1500\n2. $2,000\n\n[file]"


def test_replies_stay_in_their_mail_thread(mail):
    _, sent, _ = mail
    email_flow.handle(_reply("1. 1500\n2. $2,000", subject="Re:  Fun   Run"))
    assert sent[0][:2] == ("Proposal", "<abc@example.org>") and sent[-1][:2] == ("Re: Fun Run", "<r1@example.org>")


def test_staff_see_the_whole_text_but_not_our_older_mail(world):  # noqa: F811
    db, _ = world
    organizer_id = supabase.channel_organizer("email", ME)["id"]
    db.tables["requests"] = [{"id": "r1", "organizer_id": organizer_id}]
    email_flow.handle(_reply(APPS["gmail"].format("Hello,\n\nCan we meet?\n\nThanks,\nDara")))
    assert db.tables["messages"][0]["body"] == "Hello,\n\nCan we meet?\n\nThanks,\nDara" and db.tables["messages"][0]["needs_reply"] is True


def test_a_newsletter_gets_no_answer(mail):
    db, sent, _ = mail
    count, people = len(sent), len(db.tables["organizers"])
    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = "Study App <hello@news.example.com>", "New this week", "<n1@example.com>"
    msg["List-Unsubscribe"] = "<https://news.example.com/stop>"   # many newsletters have only this header
    msg.set_content("Can you learn 10 words today?")
    assert email_flow.handle(mailbox.parse(msg.as_bytes())) == "skipped"
    assert len(sent) == count and len(db.tables["organizers"]) == people


def test_the_same_pdf_again_is_not_read_again(mail):
    db, sent, _ = mail
    db.tables["drafts"][0]["status"] = "submitted"
    file_row = db.tables["proposal_files"][0]
    db.tables["requests"] = [{"id": "r1", "organizer_id": file_row["organizer_id"], "file_id": file_row["id"], "name": "Fun Run", "status": "submitted"}]
    second = _mail().replace(b"<abc@example.org>", b"<again@example.org>")   # a new mail with the same PDF
    assert email_flow.handle(mailbox.parse(second)) == "already_sent"
    assert sent[-1][2].startswith("You already sent Fun Run.") and "Tap" not in sent[-1][2] and len(db.tables["proposal_files"]) == 1
