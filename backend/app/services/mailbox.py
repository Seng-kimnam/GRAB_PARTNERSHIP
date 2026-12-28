"""Email: read new mail with IMAP, and Gmail sends our replies (D-83). Owner: FS3. See docs/CHANNELS.md.

Never log addresses, subjects, mail text or file names.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
import hashlib
from html.parser import HTMLParser
import imaplib
import logging
import re
import smtplib
import ssl
import time

import httpx

from app.config import settings

log = logging.getLogger(__name__)

# The function has 25 seconds, so we always hear its answer
SEND_TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=15.0, pool=5.0)

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_PER_POLL = 20
UNREAD_FOR = timedelta(days=2)    # the live app never touches unread mail that is older
OPENED_FOR = timedelta(hours=1)   # an allowed sender gets an answer also if somebody opened the mail in Gmail first
_ADDRESS = re.compile(r"[\w.+-]+@[\w.-]+")

# Tests swap these to answer without a real mail server.
_imap = imaplib.IMAP4_SSL
_smtp = smtplib.SMTP_SSL
_transport: httpx.BaseTransport | None = None


class MailError(Exception):
    """A safe error. It never holds an address or the password. temporary: the mail was not sent, and it can work a few minutes later."""

    def __init__(self, text: str, *, temporary: bool = False):
        super().__init__(text)
        self.temporary = temporary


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


# A sign-up or login code that an app sends. Nobody wrote it
_CODE_MAIL = re.compile(r"(?:your )?(?:[\w-]+ ){0,2}?(?:verification|security|log-?in|sign-?in|sign-?up|reset|one-time|authentication) code"
                        r"(?: is)?:?\s*\d{4,8}\b", re.IGNORECASE)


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


def _sender(msg) -> tuple[str, str]:
    """The name and the lower case address in From. The address is "" if it can't be read."""
    name, address = parseaddr(str(msg.get("From", "")))
    return name, address.strip().lower() if "@" in address else ""


def parse(raw: bytes) -> Mail:
    msg = message_from_bytes(raw, policy=policy.default)
    name, sender = _sender(msg)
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
    if not mail.pdfs and _CODE_MAIL.match(mail.text):
        mail.automatic = True
    return mail


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def allowed_senders() -> set[str]:
    """EMAIL_ALLOWED_SENDERS, with commas between. Empty means everyone."""
    return {address.strip().lower() for address in settings().email_allowed_senders.split(",")} - {""}


def _known_senders() -> list[str]:
    return sorted(address for address in allowed_senders() if _ADDRESS.fullmatch(address))


def _from_any(addresses: list[str]) -> list[str]:
    """The search words for mail from one of these addresses. IMAP wants: OR FROM a OR FROM b FROM c."""
    words = []
    for left, address in zip(range(len(addresses) - 1, -1, -1), addresses):
        if not _ADDRESS.fullmatch(address):
            raise MailError("the sender is not an email address")
        words += (["OR"] if left else []) + ["FROM", f'"{address}"']
    return words


def _arrived_since(box: imaplib.IMAP4, start: datetime, *words: str) -> list[bytes]:
    """The mails in the open folder that arrived at `start` or later, and fit the search words. It does not open them."""
    day = start - timedelta(days=1)  # Gmail only knows days here, and maybe in another time zone. The exact time is checked below
    _, found = box.uid("search", None, "SINCE", f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}", *words)
    uids = (found[0] or b"").split()
    if not uids:
        return []
    _, parts = box.uid("fetch", b",".join(uids), "(INTERNALDATE)")
    keep = set()
    for part in parts:
        line = part[0] if isinstance(part, tuple) else part
        number, arrived = re.search(rb"UID (\d+)", line or b""), imaplib.Internaldate2tuple(line or b"")
        if number and arrived and time.mktime(arrived) >= int(start.timestamp()):
            keep.add(number[1])
    return [uid for uid in uids if uid in keep]


def _raw(parts: list) -> bytes | None:
    return next((p[1] for p in parts if isinstance(p, tuple)), None)


def _gmail_knows_sender(head, sender: str) -> bool:
    """DMARC passed for the address in From. Text in quotes or brackets can come from the sender, so it does not count."""
    checks = re.sub(r'"[^"]*"|\([^()]*\)', "", str(head.get("Authentication-Results", "")).lower()).split(";")
    domain = re.escape(sender.partition("@")[2])
    return any(re.match(rf"\s*dmarc=pass\s(?:.*\s)?header\.from={domain}\s*$", check, re.DOTALL) for check in checks)


def _rescue_from_spam(box: imaplib.IMAP4, start: datetime) -> None:
    """Gmail sometimes puts a real proposal in Spam, where nobody sees it. Mail from EMAIL_ALLOWED_SENDERS goes back to the
    inbox. With an empty list nothing is moved, and other mail in Spam is never opened."""
    known = _known_senders()
    if not known:
        return
    _, folders = box.list()  # the folder has another name in other languages, but always the mark \Junk
    names = [re.search(rb'"([^"]+)"\s*$', line) for line in folders if isinstance(line, bytes) and b"\\Junk" in line]
    if not names or not names[0] or box.select(f'"{names[0][1].decode()}"')[0] != "OK":
        return
    for uid in _arrived_since(box, start, *_from_any(known)):
        _, parts = box.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM AUTHENTICATION-RESULTS)])")
        head = message_from_bytes(_raw(parts) or b"", policy=policy.default)
        sender = _sender(head)[1]
        if sender in known and _gmail_knows_sender(head, sender):
            box.uid("MOVE", uid, "INBOX")
            log.warning("email: moved one from Spam to the inbox")


def _live_mail(box: imaplib.IMAP4, sender: str | None) -> list[bytes]:
    """The allowed senders first, so they never wait behind other mail. Then the other unread mail."""
    now = datetime.now(timezone.utc)
    if sender:
        box.select("INBOX")
        return _arrived_since(box, now - UNREAD_FOR, "UNSEEN", *_from_any([sender]))
    try:
        _rescue_from_spam(box, now - UNREAD_FOR)
    except imaplib.IMAP4.error as error:  # for example Spam is hidden for IMAP. The inbox still works
        log.warning("email: could not look in Spam (%s)", type(error).__name__)
    box.select("INBOX")
    known, first = _known_senders(), set()
    if known:
        first.update(_arrived_since(box, now - UNREAD_FOR, "UNSEEN", *_from_any(known)))
        first.update(_arrived_since(box, now - OPENED_FOR, *_from_any(known)))
    others = [uid for uid in _arrived_since(box, now - UNREAD_FOR, "UNSEEN") if uid not in first]
    return sorted(first, key=int) + others


def fetch_new(since: datetime | None = None, sender: str | None = None, skip: set[bytes] | None = None) -> list[tuple[bytes, bytes]]:
    """New mail in the inbox, oldest first, as (uid, raw mail). It does not mark them as read.

    With no `since`, for the live app: unread mail of the last 2 days, and mail from EMAIL_ALLOWED_SENDERS of the last hour
    also if somebody opened it. Older mail is left alone, so an old mailbox never floods the bot.
    since: mail that arrived then or later, also if it was opened already. sender: only mail from this address.
    skip: the uids we handled before. Other mails are never opened.
    """
    s = settings()
    try:
        box = _imap(s.email_imap_host, ssl_context=ssl.create_default_context())
        try:
            box.login(s.email_address, s.email_password)
            if since:
                box.select("INBOX")
                uids = _arrived_since(box, since, *_from_any([sender] if sender else []))
            else:
                uids = _live_mail(box, sender)
            mails = []
            for uid in [uid for uid in uids if uid not in (skip or ())][:MAX_PER_POLL]:
                raw = _raw(box.uid("fetch", uid, "(BODY.PEEK[])")[1])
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

    Gmail always sends it. Your computer asks Gmail itself. Render blocks the mail ports, so the live app goes through our
    Supabase function.
    """
    s = settings()
    msg = EmailMessage(policy=policy.SMTP.clone(cte_type="7bit"))
    msg["From"] = formataddr((s.email_sender_name, s.email_address))
    msg["To"] = to
    msg["Subject"] = f"Re: {subject}" if in_reply_to and not subject.lower().startswith("re:") else subject
    msg["Date"] = formatdate()
    msg["Message-ID"] = make_msgid(domain=s.email_address.split("@")[-1])
    msg["Auto-Submitted"] = "auto-replied"  # other robots should not answer it
    if in_reply_to:  # keeps the reply in the organizer's mail thread
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(text)
    if s.environment == "production":
        _send_with_function(msg, to)
    else:
        _send_smtp(msg)
    return str(msg["Message-ID"])


def _send_with_function(msg: EmailMessage, to: str) -> None:
    """supabase/functions/send-mail gives the mail to Gmail. It saves nothing."""
    s = settings()
    order = {"user": s.email_address, "password": s.email_password, "to": to, "mail": msg.as_string()}
    try:
        with httpx.Client(timeout=SEND_TIMEOUT, transport=_transport) as client:
            response = client.post(f"{s.supabase_url.rstrip('/')}/functions/v1/send-mail", json=order, headers={"apikey": s.supabase_secret_key})
    except httpx.HTTPError as error:  # after a lost answer the mail may be sent, so only a failed connection is tried again
        raise MailError(f"send failed ({type(error).__name__})",
                        temporary=isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout))) from None
    if response.status_code == 200:
        return
    try:
        reason = f"{response.status_code}, {response.json()['error']}"  # for example "login 535". Our function never puts an address in it
    except (ValueError, KeyError, TypeError):
        reason = f"{response.status_code}"  # for example 404: the function is not live
    raise MailError(f"send failed ({reason})", temporary=response.status_code in (429, 503))


def _send_smtp(msg: EmailMessage) -> None:
    s = settings()
    try:
        with _smtp(s.email_smtp_host, s.email_smtp_port, context=ssl.create_default_context(), timeout=20) as server:
            server.login(s.email_address, s.email_password)
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as error:
        raise MailError(f"send failed ({type(error).__name__})") from None
