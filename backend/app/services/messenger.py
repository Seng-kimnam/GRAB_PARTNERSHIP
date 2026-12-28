"""Facebook Messenger: check that Meta sent a request, send a reply, download a file. Owner: FS3. See docs/CHANNELS.md.

Never log the page token, a file link or message text.
"""
import hashlib
import hmac
import re
from urllib.parse import urlsplit

import httpx

from app.config import settings

GRAPH = "https://graph.facebook.com"
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT = 2000  # Messenger refuses longer texts, so we send them in parts
MAX_CARD_TEXT, MAX_CARD_BUTTONS = 640, 3  # a card: the buttons stay in the chat
MAX_QUICK_REPLIES = 13                    # chips above the keyboard: they go away with the next message
MAX_LABEL = 20
MAX_REDIRECTS = 3
# Messenger keeps sent files only on these hosts. We never open any other link (no SSRF)
FILE_HOSTS = ("fbcdn.net", "fbsbx.com")
TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=15.0, pool=5.0)

# Tests can swap this to answer without calling Meta.
_transport: httpx.BaseTransport | None = None


class MessengerError(Exception):
    """A safe error. It never holds the token or a link."""


class FileTooLargeError(MessengerError):
    pass


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, transport=_transport, follow_redirects=False)


def signature_ok(body: bytes, header: str) -> bool:
    """Meta signs every webhook body with the app secret. Without a match, the request is not from Meta."""
    secret = settings().messenger_app_secret
    if not secret or not header.startswith("sha256="):
        return False
    want = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode(), header.removeprefix("sha256=").encode())   # bytes, so strange letters give False


def split_text(text: str) -> list[str]:
    """Parts that fit in one Messenger message. It cuts at a new line or a space when it can."""
    parts = []
    while len(text) > MAX_TEXT:
        cut = max(text.rfind("\n", 1, MAX_TEXT), text.rfind(" ", 1, MAX_TEXT))
        cut = cut if cut > 0 else MAX_TEXT
        parts.append(text[:cut])
        text = text[cut:].lstrip()
    return [*parts, text] if text or not parts else parts


def send_text(psid: str, text: str) -> str:
    """Send a plain text, in parts if it is long. Returns the Messenger message id of the last part."""
    message_id = ""
    for part in split_text(text):
        message_id = _send(psid, {"text": part})
    return message_id


def _size(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2  # an emoji counts as two


def _short(text: str, size: int = MAX_LABEL) -> str:
    if _size(text) <= size:
        return text
    while _size(text) > size - 1:
        text = text[:-1]
    return text.rstrip() + "…"


def _labels(buttons: list[dict[str, str]]) -> tuple[list[str], str]:
    """Labels of 20 letters or fewer. A longer one first loses its emoji. If it is still too long, it gets a number and
    the full label goes in the text."""
    labels, full = [], []
    for button in buttons:
        label = button["text"]
        if _size(label) > MAX_LABEL:
            label = re.sub(r"^[^\w]+", "", label)
        if _size(label) > MAX_LABEL:
            full.append(f"{len(full) + 1}. {label}")
            label = _short(full[-1])
        labels.append(label)
    return labels, "\n".join(full)


def send_buttons(psid: str, text: str, keyboard: list[list[dict[str, str]]], message_id: int, *, stay: bool) -> str:
    """Send a text with Telegram's keyboard. Each payload also holds message_id, so we know which message was tapped.

    `stay` uses cards, so the buttons stay in the chat. More than 13 buttons always go in cards.
    """
    buttons = [button for row in keyboard for button in row]
    labels, full = _labels(buttons)
    text = f"{text}\n\n{full}" if full else text
    payloads = [f"{message_id}|{button['callback_data']}" for button in buttons]
    if not stay and len(buttons) <= MAX_QUICK_REPLIES:
        *first, last = split_text(text)
        for part in first:
            _send(psid, {"text": part})
        return _send(psid, {"text": last, "quick_replies": [
            {"content_type": "text", "title": label, "payload": payload} for label, payload in zip(labels, payloads)]})

    if len(text) > MAX_CARD_TEXT:  # the start goes first as plain text, the end goes in the card
        cut = max(text.find("\n", len(text) - MAX_CARD_TEXT), 0) or text.find(" ", len(text) - MAX_CARD_TEXT)
        cut = cut if cut > 0 else len(text) - MAX_CARD_TEXT
        send_text(psid, text[:cut])
        text = text[cut:].strip()
    sent = ""
    for i in range(0, len(buttons), MAX_CARD_BUTTONS):
        card = [{"type": "postback", "title": label, "payload": payload}
                for label, payload in zip(labels[i:i + MAX_CARD_BUTTONS], payloads[i:i + MAX_CARD_BUTTONS])]
        sent = _send(psid, {"attachment": {"type": "template", "payload": {
            "template_type": "button", "text": text if i == 0 else "…", "buttons": card}}})
    return sent


def get_name(psid: str) -> str:
    """The name this person uses on Facebook. "" if Facebook does not give it."""
    url = f"{GRAPH}/{settings().messenger_graph_version}/{psid}"
    headers = {"Authorization": f"Bearer {settings().messenger_page_token}"}
    try:
        with _client() as client:
            response = client.get(url, params={"fields": "name"}, headers=headers, timeout=5.0)
        name = response.json().get("name") if response.status_code == 200 else ""
    except (httpx.HTTPError, ValueError):
        return ""
    return " ".join(str(name or "").split())[:100]


def _send(psid: str, message: dict) -> str:
    url = f"{GRAPH}/{settings().messenger_graph_version}/me/messages"
    payload = {"recipient": {"id": psid}, "messaging_type": "RESPONSE", "message": message}
    headers = {"Authorization": f"Bearer {settings().messenger_page_token}"}
    try:
        with _client() as client:
            response = client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as error:
        raise MessengerError(f"send failed ({type(error).__name__})") from None
    if response.status_code != 200:
        raise MessengerError(f"send failed ({response.status_code})")
    return str(response.json().get("message_id") or "")


def file_host_ok(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in FILE_HOSTS)


def download_file(url: str) -> bytes:
    """Download a file the organizer sent. Every redirect must also go to a Meta file host."""
    try:
        with _client() as client:
            for _ in range(MAX_REDIRECTS + 1):
                if not file_host_ok(url):
                    raise MessengerError("file link is not on a Meta host")
                with client.stream("GET", url) as response:
                    if response.is_redirect:
                        url = str(response.next_request.url) if response.next_request else ""
                        continue
                    if response.status_code != 200:
                        raise MessengerError(f"download failed ({response.status_code})")
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        data.extend(chunk)
                        if len(data) > MAX_FILE_BYTES:
                            raise FileTooLargeError("file is over 20 MB")
                    return bytes(data)
    except httpx.HTTPError as error:
        raise MessengerError(f"download failed ({type(error).__name__})") from None
    raise MessengerError("too many redirects")
