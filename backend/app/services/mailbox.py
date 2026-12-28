"""Email: read new mail with IMAP and reply with Brevo (or SMTP on your computer). Owner: FS3. See docs/CHANNELS.md.

Never log addresses, subjects, mail text or file names.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr
import hashlib
from html.parser import HTMLParser
import imaplib
import re
import smtplib
import ssl
import time

import httpx

from app.config import settings

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
BREVO_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=15.0, pool=5.0)

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_PER_POLL = 20
_ADDRESS = re.compile(r"[\w.+-]+@[\w.-]+")

# Tests swap these to answer without a real mail server.
_imap = imaplib.IMAP4_SSL
_smtp = smtplib.SMTP_SSL
_transport: httpx.BaseTransport | None = None


class MailError(Exception):
    """A safe error. It never holds an address or the password."""


@dataclass
class Mail:
    message_id: str
    sender: str                       # lower case address, "" if it can't be read
    sender_name: str
    subject: str
    text: str = ""                    # only what they wrote now, without the older mail below it
    pdfs: list[tuple[str, bytes]] = field(default_factory=list)
    other_files: int = 0
    too_big: bool = False
    automatic: bool = False           # an auto-reply, a list or a bounce. We never answer it
    not_trusted: bool = False         # the mail server says the sender address may be fake


def is_on() -> bool:
    s = settings()
    return bool(s.email_address and s.email_password)


def _trust_failed(msg) -> bool:
    """Gmail adds Authentication-Results at the top. If neither SPF nor DKIM passed, the From address may be fake."""
    first = msg.get("Authentication-Results")
    if first is None:
        return False  # a local test server adds nothing
    text = str(first).lower()
    return "dkim=pass" not in text and "spf=pass" not in text


# Mail that a company sends to many people. A person never writes from these
_ROBOT_NAME = re.compile(r"(?:.*[._+-])?(?:no[._-]?reply|do[._-]?not[._-]?reply|newsletters?|news|mailer|mailer-daemon|postmaster|bounces?"
                         r"|notifications?|notify|marketing|promo(?:tions?)?|updates?|alerts?)(?:[._+-].*)?")
_BULK_HEADERS = ("List-Id", "List-Unsubscribe", "List-Unsubscribe-Post", "Feedback-ID", "X-Autoreply", "X-Autorespond",
                 "X-Campaign", "X-CampaignID", "X-SG-EID", "X-Mailgun-Sid", "X-SES-Outgoing")


def _is_automatic(msg, sender: str) -> bool:
    if str(msg.get("Auto-Submitted", "no")).lower() != "no":
        return True
    if str(msg.get("Precedence", "")).lower() in ("bulk", "list", "junk"):
        return True
    if any(msg.get(name) for name in _BULK_HEADERS):
        return True
    local, _, domain = sender.partition("@")
    # Apple hides the real address of a company like this: news_at_shop_com_x1@privaterelay.appleid.com
    relayed = domain == "privaterelay.appleid.com" and "_at_" in local
    news_domain = domain.startswith(("newsletter.", "newsletters.", "news.", "marketing."))
    return relayed or news_domain or bool(_ROBOT_NAME.fullmatch(local)) or sender == settings().email_address.lower()


# A reply holds our older mail again. Each mail app marks the start in its own way ---------------
_WROTE = re.compile(r"^[ \t]*On\b(?=[^\n]*(?:\n[^\n]*){0,2}?\d{4}|[^\n]*\d{1,2}:\d{2})[^\n]*(?:\n[^\n]+){0,2}?\bwrote:[ \t]*$", re.MULTILINE)
_ANY_LANGUAGE_WROTE = re.compile(r"^[^\n>]*<[^<>\s]+@[^<>\s]+>[^\n]*(?:\n[^\n>]+)?\n\s*(?=>)", re.MULTILINE)
_OUTLOOK = re.compile(r"^[ \t]*(?:_{10,}\s*\n\s*)?\*?From:\*?[^\n]+\n(?:[^\n]+\n){0,2}?\*?(?:Sent|Date|To|Subject):", re.MULTILINE)
_ORIGINAL = re.compile(r"^[ \t]*-{2,}\s*(?:Original Message|Forwarded message)\s*-{2,}", re.MULTILINE | re.IGNORECASE)
_SIGNATURE = re.compile(r"^-- ?$", re.MULTILINE)
_PHONE_FOOTER = re.compile(r"^[ \t]*(?:Sent from my \w+.*|Sent from (?:Outlook|Mail|Yahoo|Gmail)\b.*|Get Outlook for .*)$", re.MULTILINE | re.IGNORECASE)
_GREETING = re.compile(r"^(?:hi|hello|hey|dear|good (?:morning|afternoon|evening))\b[^\d\n]{0,40}[,!.]?$", re.IGNORECASE)
_SIGN_OFF = re.compile(r"^(?:(?:best|kind|warm|many)\s+)?(?:regards|wishes|thanks|thank you(?: (?:so|very) much)?|sincerely|cheers|yours \w+)[,.!]*$", re.IGNORECASE)


def new_text(text: str) -> str:
    """Only what the person wrote now: no older mail, no "Sent from my iPhone"."""
    text = text.replace("\r\n", "\n").replace("\xa0", " ")
    for start in (_ORIGINAL, _OUTLOOK):
        found = start.search(text)
        if found:
            text = text[:found.start()]
    found = _WROTE.search(text)
    if found:
        below = text[found.end():]
        # with ">" in front of the old lines, the person may have answered between them
        text = text[:found.start()] + (below if below.lstrip().startswith(">") else "")
    text = _ANY_LANGUAGE_WROTE.sub("", text)
    text = "\n".join(line for line in text.split("\n") if not line.lstrip().startswith(">"))
    found = _SIGNATURE.search(text)
    if found:
        text = text[:found.start()]
    return re.sub(r"\n{3,}", "\n\n", _PHONE_FOOTER.sub("", text)).strip()


def answer_only(text: str) -> str:
    """The answer without "Hello," above it and "Best regards, Dara" below it. Staff still see the whole text."""
    lines = [line.strip() for line in text.strip().split("\n")]
    if len(lines) > 1 and _GREETING.match(lines[0]):
        lines = lines[1:]
    lines = "\n".join(lines).strip().split("\n")
    for i, line in enumerate(lines):
        if i and _SIGN_OFF.match(line) and not any(re.match(r"\d+[.)]\s", below) for below in lines[i + 1:]):
            lines = lines[:i]
            break
    return "\n".join(lines).strip()


class _HtmlText(HTMLParser):
    """The words of an HTML mail. It leaves out the older mail that Gmail, Outlook and Apple put below."""
    SKIP = {"style", "script", "head", "title", "blockquote"}
    BREAKS = {"br", "p", "div", "tr", "li", "h1", "h2", "h3"}
    VOID = {"br", "img", "hr", "meta", "link", "input", "col", "wbr"}

    def __init__(self) -> None:
        super().__init__()
        self.out: list[str] = []
        self.open: list[tuple[str, bool]] = []  # each open tag, and if we skip what is in it
        self.lists: list[int] = []
        self.ended = False                       # Outlook: everything after this mark is the older mail

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if a.get("id") in ("appendonsend", "divRplyFwdMsg"):
            self.ended = True
        if tag == "ol":
            self.lists.append(0)
        if tag in self.BREAKS:
            self.handle_data("\n")
        if tag == "li" and self.lists:
            self.lists[-1] += 1
            self.handle_data(f"{self.lists[-1]}. ")
        if tag not in self.VOID:
            classes = a.get("class", "").split()
            self.open.append((tag, tag in self.SKIP or "gmail_quote" in classes or "gmail_signature" in classes))

    def handle_endtag(self, tag):
        if tag == "ol" and self.lists:
            self.lists.pop()
        if any(t == tag for t, _ in self.open):
            while self.open.pop()[0] != tag:
                pass
        if tag in ("p", "div", "tr"):
            self.handle_data("\n")

    def handle_data(self, data):
        if not self.ended and not any(skip for _, skip in self.open):
            self.out.append(data if data == "\n" else re.sub(r"\s+", " ", data))


def _html_text(html: str) -> str:
    reader = _HtmlText()
    reader.feed(html)
    reader.close()
    return re.sub(r" *\n *", "\n", "".join(reader.out))


def _body_text(msg) -> str:
    for kind in ("plain", "html"):
        body = msg.get_body(preferencelist=(kind,))
        if body is None:
            continue
        try:
            text = body.get_content()
        except (LookupError, ValueError):
            continue
        text = new_text(_html_text(text) if kind == "html" else text)
        if text:
            return text[:4000]
    return ""


def _is_logo(part) -> bool:
    """A picture inside the text, like a logo in a signature. It is not a file they sent."""
    return part.get_content_maintype() == "image" and (part.get_content_disposition() == "inline" or bool(part.get("Content-ID")))


def parse(raw: bytes) -> Mail:
    msg = message_from_bytes(raw, policy=policy.default)
    name, address = parseaddr(str(msg.get("From", "")))
    sender = address.strip().lower() if "@" in address else ""
    message_id = str(msg.get("Message-ID", "")).strip() or "sha256:" + hashlib.sha256(raw).hexdigest()
    mail = Mail(message_id=message_id[:300], sender=sender, sender_name=name.strip()[:100],
                subject=" ".join(str(msg.get("Subject", "")).split())[:200], text=_body_text(msg))
    mail.automatic = _is_automatic(msg, sender)
    mail.not_trusted = _trust_failed(msg)
    for part in msg.iter_attachments():
        file_name = part.get_filename() or ""
        is_pdf = part.get_content_type() == "application/pdf" or file_name.lower().endswith(".pdf")
        if not is_pdf:
            mail.other_files += 0 if _is_logo(part) else 1
            continue
        data = part.get_payload(decode=True) or b""
        if len(data) > MAX_FILE_BYTES:
            mail.too_big = True
            continue
        mail.pdfs.append((file_name or "proposal.pdf", data))
    return mail


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def allowed_senders() -> set[str]:
    """EMAIL_ALLOWED_SENDERS, with commas between. Empty means everyone."""
    return {address.strip().lower() for address in settings().email_allowed_senders.split(",")} - {""}


def _allowed_first(box: imaplib.IMAP4, uids: list[bytes], since: datetime | None) -> list[bytes]:
    """Mail from the allowed senders goes first. In a full mailbox it would wait behind all the old unread mail."""
    first: set[bytes] = set()
    for address in sorted(allowed_senders()):
        if _ADDRESS.fullmatch(address):
            _, found = box.uid("search", None, *_search(since, address))
            first.update((found[0] or b"").split())
    return [uid for uid in uids if uid in first] + [uid for uid in uids if uid not in first]


def _search(since: datetime | None, sender: str | None) -> list[str]:
    words = [] if since else ["UNSEEN"]  # with a start time, a mail that somebody opened in Gmail still counts
    if since:  # Gmail only knows days here, and maybe in another time zone. _arrived_after checks the exact time
        day = since - timedelta(days=1)
        words += ["SINCE", f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}"]
    if sender:
        if not _ADDRESS.fullmatch(sender):
            raise MailError("the sender is not an email address")
        words += ["FROM", f'"{sender}"']
    return words


def _arrived_after(box: imaplib.IMAP4, uids: list[bytes], since: datetime) -> list[bytes]:
    """Only the mails that arrived at `since` or later. It asks for the times, not for the mails."""
    if not uids:
        return []
    _, parts = box.uid("fetch", b",".join(uids), "(INTERNALDATE)")
    keep = set()
    for part in parts:
        line = part[0] if isinstance(part, tuple) else part
        number, arrived = re.search(rb"UID (\d+)", line or b""), imaplib.Internaldate2tuple(line or b"")
        if number and arrived and time.mktime(arrived) >= int(since.timestamp()):
            keep.add(number[1])
    return [uid for uid in uids if uid in keep]


def fetch_new(since: datetime | None = None, sender: str | None = None, skip: set[bytes] | None = None) -> list[tuple[bytes, bytes]]:
    """Unread mail in the inbox, oldest first, as (uid, raw mail). It does not mark them as read.

    since: mail that arrived then or later, also if it was opened already. sender: only mail from this address.
    skip: the uids we handled before. Other mails are never opened.
    """
    s = settings()
    try:
        box = _imap(s.email_imap_host, ssl_context=ssl.create_default_context())
        try:
            box.login(s.email_address, s.email_password)
            box.select("INBOX")
            _, found = box.uid("search", None, *_search(since, sender))
            uids = [uid for uid in (found[0] or b"").split() if uid not in (skip or ())]
            if since:
                uids = _arrived_after(box, uids, since)
            if not sender:
                uids = _allowed_first(box, uids, since)
            mails = []
            for uid in uids[:MAX_PER_POLL]:
                _, parts = box.uid("fetch", uid, "(BODY.PEEK[])")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                if raw:
                    mails.append((uid, raw))
            return mails
        finally:
            box.logout()
    except (imaplib.IMAP4.error, OSError) as error:
        raise MailError(f"read failed ({type(error).__name__})") from None


def mark_read(uids: list[bytes]) -> None:
    if not uids:
        return
    s = settings()
    try:
        box = _imap(s.email_imap_host, ssl_context=ssl.create_default_context())
        try:
            box.login(s.email_address, s.email_password)
            box.select("INBOX")
            box.uid("store", b",".join(uids), "+FLAGS", "(\\Seen)")
        finally:
            box.logout()
    except (imaplib.IMAP4.error, OSError) as error:
        raise MailError(f"mark failed ({type(error).__name__})") from None


def send(to: str, subject: str, text: str, in_reply_to: str | None = None) -> str:
    """Send one plain text mail from the proposals address. Returns its Message-ID.

    Brevo when BREVO_API_KEY is set (Render blocks mail ports). Otherwise SMTP, for your own computer.
    """
    if in_reply_to and not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    if settings().brevo_api_key:
        return _send_brevo(to, subject, text, in_reply_to)
    return _send_smtp(to, subject, text, in_reply_to)


def _send_brevo(to: str, subject: str, text: str, in_reply_to: str | None) -> str:
    s = settings()
    payload: dict = {
        "sender": {"email": s.email_address, "name": s.email_sender_name},
        "to": [{"email": to}],
        "replyTo": {"email": s.email_address},  # so the organizer's answer comes back to the mailbox we read
        "subject": subject,
        "textContent": text,
        "headers": {"Auto-Submitted": "auto-replied"},
    }
    if in_reply_to:  # keeps the reply in the organizer's mail thread
        payload["headers"].update({"In-Reply-To": in_reply_to, "References": in_reply_to})
    try:
        with httpx.Client(timeout=BREVO_TIMEOUT, transport=_transport) as client:
            response = client.post(BREVO_URL, json=payload, headers={"api-key": s.brevo_api_key, "accept": "application/json"})
    except httpx.HTTPError as error:
        raise MailError(f"send failed ({type(error).__name__})") from None
    if response.status_code not in (200, 201, 202):
        raise MailError(f"send failed ({response.status_code})")
    return str(response.json().get("messageId") or "")


def _send_smtp(to: str, subject: str, text: str, in_reply_to: str | None) -> str:
    s = settings()
    msg = EmailMessage()
    msg["From"] = s.email_address
    msg["To"] = to
    msg["Subject"] = subject
    msg["Auto-Submitted"] = "auto-replied"  # other robots should not answer it
    msg["Message-ID"] = make_msgid(domain=s.email_address.split("@")[-1])
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(text)
    try:
        with _smtp(s.email_smtp_host, s.email_smtp_port, context=ssl.create_default_context()) as server:
            server.login(s.email_address, s.email_password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as error:
        raise MailError(f"send failed ({type(error).__name__})") from None
    return str(msg["Message-ID"])
