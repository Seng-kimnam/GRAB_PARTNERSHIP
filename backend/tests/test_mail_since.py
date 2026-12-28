"""For a test we read only new mail, never the thousands of old ones. The mailbox is fake."""
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.services import mailbox
from scripts import poll_email

NOW = datetime(2026, 12, 28, 7, 0, tzinfo=timezone.utc)   # 14:00 in Phnom Penh


class Box:
    """Mail 1 is from yesterday, 2 from an hour ago, 3 from a minute ago (told in another time zone), 4 from now."""
    arrived = {b"1": "27-Dec-2026 07:00:00 +0000", b"2": "28-Dec-2026 06:00:00 +0000", b"3": "27-Dec-2026 22:59:00 -0800", b"4": "28-Dec-2026 07:00:05 +0000"}

    def __init__(self):
        self.searched, self.opened = [], []

    def __call__(self, *_, **__):
        return self

    def login(self, *_): pass
    def select(self, *_): pass
    def logout(self): pass

    def uid(self, command, *args):
        if command == "search":
            self.searched.append(args[1:])
            return "OK", [b" ".join(self.arrived)]
        if args[1] == "(INTERNALDATE)":
            return "OK", [b'%s (UID %s INTERNALDATE "%s")' % (u, u, self.arrived[u].encode()) for u in args[0].split(b",")]
        self.opened.append(args[0])
        return "OK", [(b"x", b"raw " + args[0]), b")"]


@pytest.fixture
def box(monkeypatch):
    fake = Box()
    monkeypatch.setattr(mailbox, "_imap", fake)
    monkeypatch.setattr(settings(), "email_address", "proposals@example.com")
    monkeypatch.setattr(settings(), "email_password", "x")
    return fake


def test_only_mail_from_2_minutes_ago_on_is_opened(box):
    mails = mailbox.fetch_new(NOW - timedelta(minutes=2))
    assert [uid for uid, _ in mails] == [b"3", b"4"] == box.opened
    assert box.searched == [("SINCE", "27-Dec-2026")]


def test_thousands_of_old_mails_do_not_hide_the_new_one(box, monkeypatch):
    many = {str(n).encode(): "28-Dec-2026 01:00:00 +0000" for n in range(1000, 3000)}
    monkeypatch.setattr(Box, "arrived", {**many, b"9999": "28-Dec-2026 06:59:30 +0000"})
    assert [uid for uid, _ in mailbox.fetch_new(NOW - timedelta(minutes=2))] == [b"9999"]


def test_only_one_sender(box):
    mailbox.fetch_new(NOW, "me@example.com")
    assert box.searched == [("SINCE", "27-Dec-2026", "FROM", '"me@example.com"')]
    with pytest.raises(mailbox.MailError):
        mailbox.fetch_new(NOW, 'me@example.com" ALL "')


def test_without_a_start_it_reads_every_unread_mail(box):
    assert len(mailbox.fetch_new()) == 4 and box.searched == [("UNSEEN",)]


def test_the_script_starts_2_minutes_ago_unless_you_ask_for_all():
    ago = datetime.now().astimezone() - poll_email.start_time(poll_email.options([]))
    assert abs(ago - timedelta(minutes=2)) < timedelta(seconds=5)
    assert poll_email.start_time(poll_email.options(["--all"])) is None
    assert poll_email.options(["--from", "me@example.com"]).sender == "me@example.com"


def test_a_mail_is_handled_once_also_if_it_was_opened_in_gmail(box, monkeypatch):
    from app.channels import email_flow
    got = []
    monkeypatch.setattr(mailbox, "parse", lambda raw: raw)
    monkeypatch.setattr(email_flow, "handle", got.append)
    handled = set()
    assert [email_flow.poll(NOW - timedelta(minutes=2), None, handled) for _ in range(2)] == [2, 0]
    assert got == [b"raw 3", b"raw 4"] and "UNSEEN" not in box.searched[0]


def test_allowed_senders_do_not_wait_behind_old_unread_mail(box, monkeypatch):
    many = {str(n).encode(): "01-Dec-2026 01:00:00 +0000" for n in range(1000, 3000)}
    monkeypatch.setattr(Box, "arrived", {**many, b"9998": "28-Dec-2026 06:59:00 +0000", b"9999": "28-Dec-2026 06:59:30 +0000"})
    normal = box.uid
    theirs = {'"dara@example.org"': b"9999", '"malis@example.org"': b"9998"}

    def uid(command, *args):
        if command == "search" and "FROM" in args:
            return "OK", [theirs[args[-1]]]
        return normal(command, *args)
    monkeypatch.setattr(box, "uid", uid)
    monkeypatch.setattr(settings(), "email_allowed_senders", 'Dara@example.org, malis@example.org, bad" ALL "')
    uids = [uid for uid, _ in mailbox.fetch_new()]
    assert uids[:3] == [b"9998", b"9999", b"1000"] and len(uids) == mailbox.MAX_PER_POLL
