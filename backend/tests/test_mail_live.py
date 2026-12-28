"""What the live app reads from the mailbox. The mailbox is fake, but it answers IMAP searches like Gmail."""
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy
import imaplib
import re

import pytest

from app.bot import messages
from app.channels import email_flow
from app.config import settings
from app.services import mailbox, supabase
from tests.test_channels import PDF, _mail, on, world  # noqa: F401

REAL = "mx.google.com; dkim=pass header.i=@example.org; spf=pass smtp.mailfrom=dara@example.org; dmarc=pass (p=NONE dis=NONE) header.from=example.org"


class Gmail:
    def __init__(self):
        self.folders = {"INBOX": {}, "[Gmail]/Spam": {}}
        self.opened, self.selected, self.next = [], [], 1

    def add(self, *, ago=timedelta(minutes=5), folder="INBOX", seen=False, message_id=None, auth=None, **mail) -> bytes:
        headers = {"Authentication-Results": auth} if auth else {}
        raw = _mail(headers=headers, **mail).replace(b"<abc@example.org>", f"<{message_id or self.next}@example.org>".encode())
        uid, self.next = str(self.next).encode(), self.next + 1
        self.folders[folder][uid] = {"raw": raw, "at": datetime.now(timezone.utc) - ago, "seen": seen}
        return uid

    def __call__(self, *_, **__):
        return self

    def login(self, *_): pass
    def logout(self): pass

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"'] + [b'(\\HasNoChildren \\Junk) "/" "%s"' % n.encode() for n in self.folders if n != "INBOX"]

    def select(self, name):
        self.folder = name.strip('"')
        self.selected.append(self.folder)
        return "OK", [b""]

    def _fits(self, mail, words) -> bool:
        words, senders = list(words), []
        sender = str(message_from_bytes(mail["raw"], policy=policy.default)["From"]).lower()
        while words:
            word = words.pop(0)
            if word == "UNSEEN" and mail["seen"]:
                return False
            if word == "SINCE" and mail["at"].date() < datetime.strptime(words.pop(0), "%d-%b-%Y").date():
                return False
            if word == "FROM":
                senders.append(words.pop(0).strip('"'))
        return not senders or any(s in sender for s in senders)

    def uid(self, command, *args):
        box = self.folders[self.folder]
        if command == "search":
            assert args[1:].count("OR") == max(args[1:].count("FROM") - 1, 0)   # or Gmail refuses the search
            return "OK", [b" ".join(u for u, mail in box.items() if self._fits(mail, args[1:]))]
        uids = args[0].split(b",")
        if command == "store":
            for u in uids:
                box[u]["seen"] = True
        elif command == "MOVE":
            for u in uids:
                self.folders[args[1]][str(self.next).encode()] = box.pop(u)
                self.next += 1
        elif args[1] == "(INTERNALDATE)":
            return "OK", [b'1 (UID %s INTERNALDATE "%s")' % (u, box[u]["at"].strftime("%d-%b-%Y %H:%M:%S +0000").encode()) for u in uids]
        elif "HEADER.FIELDS" in args[1]:
            return "OK", [(b"x", box[uids[0]]["raw"].split(b"\n\n")[0] + b"\n\n"), b")"]
        else:
            self.opened.append(uids[0])
            return "OK", [(b"x", box[uids[0]]["raw"]), b")"]
        return "OK", [b""]

    def seen(self, uid, folder="INBOX"):
        return self.folders[folder][uid]["seen"]


@pytest.fixture
def gmail(world, monkeypatch):  # noqa: F811
    fake = Gmail()
    monkeypatch.setattr(mailbox, "_imap", fake)
    monkeypatch.setattr(settings(), "email_allowed_senders", "dara@example.org, malis@example.org, sok@example.org")
    monkeypatch.setattr(email_flow, "_handled", set())
    monkeypatch.setattr(email_flow, "_failed", {})
    fake.db, fake.sent = world
    return fake


def texts(gmail):
    return [text for _, _, text in gmail.sent]


def test_a_mail_that_somebody_opened_first_is_answered_once(gmail):
    gmail.add(seen=True, ago=timedelta(minutes=20))
    assert [email_flow.poll() for _ in range(3)] == [1, 0, 0]
    assert texts(gmail) == [messages.READING] and gmail.opened == [b"1"]   # it is not downloaded again every 30 seconds
    email_flow._handled.clear()   # the app starts again
    email_flow.poll()
    assert texts(gmail) == [messages.READING]


def test_an_opened_mail_from_this_morning_is_left_alone(gmail):
    gmail.add(seen=True, ago=timedelta(hours=3))
    assert email_flow.poll() == 0 and gmail.opened == []


def test_old_unread_mail_is_never_opened_or_marked(gmail):
    old = [gmail.add(ago=timedelta(days=5)), gmail.add(ago=timedelta(days=5), sender="shop@example.com")]
    assert email_flow.poll() == 0
    assert gmail.opened == [] and not any(gmail.seen(uid) for uid in old)


def test_new_mail_from_others_is_marked_read_with_no_answer(gmail):
    other = gmail.add(sender="shop@example.com")
    assert email_flow.poll() == 1
    assert gmail.seen(other) and gmail.sent == [] and not gmail.db.tables.get("organizers")


def test_allowed_senders_go_before_other_mail(gmail):
    for _ in range(mailbox.MAX_PER_POLL + 5):
        gmail.add(sender="shop@example.com", ago=timedelta(hours=9))
    gmail.add(sender="malis@example.org")
    assert email_flow.poll() == mailbox.MAX_PER_POLL
    assert gmail.opened[0] == b"26" and texts(gmail) == [messages.READING]


def test_a_proposal_in_spam_goes_to_the_inbox_and_is_answered(gmail, caplog):
    gmail.add(folder="[Gmail]/Spam", auth=REAL)
    assert email_flow.poll() == 1
    assert texts(gmail) == [messages.READING] and gmail.folders["[Gmail]/Spam"] == {} and len(gmail.folders["INBOX"]) == 1
    assert "moved one from Spam" in caplog.text and "dara" not in caplog.text.lower()
    assert email_flow.poll() == 0


@pytest.mark.parametrize("mail", [
    {"auth": "mx.google.com; dkim=pass header.i=@bad.com; spf=pass smtp.mailfrom=x@bad.com; dmarc=fail (p=NONE) header.from=example.org"},
    {"auth": 'mx.google.com; spf=pass (domain of "x; dmarc=pass header.from=example.org"@bad.com) smtp.mailfrom=x@bad.com'},
    {"auth": "mx.google.com; spf=pass (a; dmarc=pass header.from=example.org) smtp.mailfrom=x@bad.com"},
    {"auth": "mx.google.com; dmarc=pass header.from=bad.com"},
    {"auth": "mx.google.com; dmarc=pass header.from=example.org.bad.com"},
    {},
    {"auth": REAL, "sender": "notdara@example.org"},        # Gmail also finds a longer address
    {"auth": REAL, "sender": '"dara@example.org" <x@bad.com>'},
])
def test_other_or_fake_mail_stays_in_spam(gmail, mail):
    uid = gmail.add(folder="[Gmail]/Spam", **mail)
    assert email_flow.poll() == 0
    assert uid in gmail.folders["[Gmail]/Spam"] and gmail.opened == [] and gmail.sent == []


def test_with_an_empty_list_spam_is_never_opened_and_only_unread_mail_counts(gmail, monkeypatch):
    monkeypatch.setattr(settings(), "email_allowed_senders", "")
    gmail.add(folder="[Gmail]/Spam", auth=REAL)
    gmail.add(seen=True)
    gmail.add(sender="new@example.com")
    assert email_flow.poll() == 1
    assert gmail.selected.count("[Gmail]/Spam") == 0 and gmail.opened == [b"3"] and texts(gmail) == [messages.READING]


def test_the_inbox_still_works_without_the_spam_folder(gmail, monkeypatch, caplog):
    del gmail.folders["[Gmail]/Spam"]
    gmail.add()
    assert email_flow.poll() == 1

    def broken():
        raise imaplib.IMAP4.error("no")
    monkeypatch.setattr(gmail, "list", broken)
    gmail.add(sender="malis@example.org")
    assert email_flow.poll() == 1 and "could not look in Spam" in caplog.text
    assert texts(gmail) == [messages.READING] * 2


def test_a_mail_is_not_lost_when_the_database_is_away(gmail, monkeypatch, caplog):
    uid, real, broken = gmail.add(), supabase.channel_organizer, [True]

    def organizer(*args):
        if broken.pop() if broken else False:
            raise ConnectionError("dara@example.org")
        return real(*args)
    monkeypatch.setattr(supabase, "channel_organizer", organizer)
    assert email_flow.poll() == 0 and not gmail.seen(uid) and gmail.sent == []
    assert email_flow.poll() == 1 and gmail.seen(uid) and texts(gmail) == [messages.READING]
    assert email_flow.poll() == 0 and email_flow._failed == {} and "dara" not in caplog.text


def test_a_mail_that_always_breaks_is_tried_3_times(gmail, monkeypatch):
    uid, tries = gmail.add(), []

    def organizer(*_):
        tries.append(1)
        raise ConnectionError
    monkeypatch.setattr(supabase, "channel_organizer", organizer)
    assert [email_flow.poll() for _ in range(5)] == [0, 0, 1, 0, 0]
    assert len(tries) == 3 and gmail.seen(uid) and email_flow._failed == {}


@pytest.mark.parametrize("text", ["Your verification code is 258054", "Your password reset code is 123456\n\nIt works for 10 minutes.",
                                  "Your sign-up code: 1234", "Security code 99887766"])
def test_a_login_code_gets_no_answer(gmail, text, caplog):
    uid = gmail.add(text=text, pdfs=())
    assert email_flow.poll() == 1 and gmail.seen(uid)
    assert gmail.sent == [] and not gmail.db.tables.get("organizers")
    assert "email: skipped" in caplog.text and not re.search(r"\d{4,}", caplog.text)


@pytest.mark.parametrize("text", ["Our security plan is ready. Code 1234", "What is the promo code for 2027 riders?", "012345678"])
def test_a_normal_text_about_a_code_is_answered(gmail, text):
    gmail.add(text=text, pdfs=())
    email_flow.poll()
    assert texts(gmail) == [messages.CHANNEL_SEND_PDF.format(max=3)]


def test_a_proposal_with_a_code_text_is_still_read(gmail):
    gmail.add(text="Your verification code is 258054", pdfs=(("Run.pdf", PDF),))
    email_flow.poll()
    assert texts(gmail) == [messages.READING]
