"""A dropped connection to Supabase must not lose a message without a reply (D-80)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from app.bot import handlers, messages
from app.config import settings
from app.services import supabase

MESSAGE = {"message": {"chat": {"id": 111, "type": "private"}, "text": "hello"}}
TAP = {"callback_query": {"id": "1", "data": "menu:home", "message": {"chat": {"id": 111, "type": "private"}}}}
GROUP = {"message": {"chat": {"id": -100, "type": "supergroup"}, "text": "hello"}}


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(handlers.telegram, "send_message", lambda chat_id, text: out.append((chat_id, text)))
    return out


def dropped(*_):
    raise httpx.RemoteProtocolError("Server disconnected")


@pytest.mark.parametrize("update", [MESSAGE, TAP])
def test_a_failed_message_or_tap_gets_one_reply_and_stays_in_the_log(monkeypatch, sent, update):
    monkeypatch.setattr(handlers, "_handle_message", dropped)
    monkeypatch.setattr(handlers, "_handle_callback", dropped)
    with pytest.raises(httpx.RemoteProtocolError):
        handlers.handle(update)
    assert sent == [(111, messages.TRY_AGAIN)]


def test_a_group_never_gets_it(monkeypatch, sent):
    monkeypatch.setattr(handlers, "_handle_message", dropped)
    with pytest.raises(httpx.RemoteProtocolError):
        handlers.handle(GROUP)
    assert sent == []


def test_the_first_error_is_kept_when_telegram_fails_too(monkeypatch):
    monkeypatch.setattr(handlers, "_handle_message", dropped)
    monkeypatch.setattr(handlers.telegram, "send_message", lambda *_: 1 / 0)
    with pytest.raises(httpx.RemoteProtocolError):
        handlers.handle(MESSAGE)


def test_the_database_client_uses_http_1_and_sends_the_key(monkeypatch):
    seen = []

    class Fake(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            seen.append((self.path.split("?")[0], self.request_version, self.headers["apikey"], body))
            reply = json.dumps([body]).encode()
            self.send_response(201)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(settings(), "supabase_url", f"http://127.0.0.1:{server.server_port}")
    supabase.db.cache_clear()
    try:
        client = supabase.db()
        assert supabase.save_update(7) is True
        assert seen == [("/rest/v1/telegram_updates", "HTTP/1.1", settings().supabase_secret_key, {"update_id": 7})]
        assert client.postgrest.session._transport._pool._http2 is False   # over https too
    finally:
        client.postgrest.session.close()
        supabase.db.cache_clear()
        server.shutdown()
        server.server_close()
