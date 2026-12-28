"""The first checks from docs/SECURITY.md. No real services are called."""
import runpy

import pytest
from fastapi import Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.bot import handlers
from app.config import settings
from app.main import app
from app.security import admin_only
from app.services import jobs, reminders, supabase

ID = "00000000-0000-0000-0000-000000000001"
APPROVE = f"/api/v1/requests/{ID}/approve"
AUTH = {"Authorization": "Bearer good"}
SECRET = {"X-Telegram-Bot-Api-Secret-Token": "test-webhook-secret"}


@app.get("/test-admin")
def _admin(_=Depends(admin_only)):
    return {"ok": True}


@pytest.fixture
def client(monkeypatch):
    staff = {"user_id": ID, "display_name": "Dara", "role": "reviewer", "disabled_at": None}
    monkeypatch.setattr(supabase, "user_id_from_token", lambda t: ID if t == "good" else None)
    monkeypatch.setattr(supabase, "get_staff", lambda _: staff)
    c = TestClient(app)
    c.staff = staff
    return c


def test_health(client):
    assert client.get("/health").json() == {"ok": True}


def test_no_or_bad_sign_in(client):
    assert client.post(APPROVE, json={}).status_code == 401
    assert client.post(APPROVE, json={}, headers={"Authorization": "Bearer bad"}).status_code == 401


def test_signed_in_but_not_staff(client, monkeypatch):
    monkeypatch.setattr(supabase, "get_staff", lambda _: None)
    assert client.post(APPROVE, json={}, headers=AUTH).status_code == 403


def test_access_turned_off(client):
    client.staff["disabled_at"] = "2026-12-24"
    assert client.post(APPROVE, json={}, headers=AUTH).status_code == 403


def test_admin_pages(client):
    assert client.get("/test-admin", headers=AUTH).status_code == 403
    client.staff["role"] = "admin"
    assert client.get("/test-admin", headers=AUTH).status_code == 200


@pytest.mark.parametrize("path, body", [
    ("approve", {}), ("approve-counter", {"offer_id": ID}), ("offers", {"amount": 100, "includes": "logo"}), ("offers/keep", None),
    ("ask", {"question": "Who comes?"}), ("draft", {"for": "info"}), ("decline", {"reason": "Too late"})])
def test_only_a_reviewer_decides(client, monkeypatch, path, body):
    monkeypatch.setattr(supabase, "_rpc", lambda *a: pytest.fail("An admin made a decision"))
    client.staff["role"] = "admin"
    r = client.post(f"/api/v1/requests/{ID}/{path}", json=body, headers=AUTH)
    assert (r.status_code, r.json()["detail"]) == (403, "Only a reviewer can decide.")


@pytest.mark.parametrize("extra", [{"amount": 1}, {"status": "approved"}, {"role": "admin"}])
def test_approve_refuses_extra_fields(client, extra):
    assert client.post(APPROVE, json=extra, headers=AUTH).status_code == 422


def test_approve_sends_only_the_package(client, monkeypatch):
    seen = []
    monkeypatch.setattr(supabase, "approve", lambda *a: seen.append(a) or 5000)
    assert client.post(APPROVE, json={"package_id": 2}, headers=AUTH).json() == {"amount": 5000}
    assert seen == [(ID, ID, 2)]


def test_approve_counter_needs_the_offer_and_no_amount(client, monkeypatch):
    seen = []
    monkeypatch.setattr(supabase, "approve_counter", lambda *a: seen.append(a) or 2000)
    url = f"/api/v1/requests/{ID}/approve-counter"
    assert client.post(url, json={"offer_id": ID}).status_code == 401
    assert client.post(url, json={}, headers=AUTH).status_code == 422
    assert client.post(url, json={"offer_id": ID, "amount": 9}, headers=AUTH).status_code == 422
    assert client.post(url, json={"offer_id": ID}, headers=AUTH).json() == {"amount": 2000}
    assert seen == [(ID, ID, ID)]


def test_ask_and_decline_need_text(client, monkeypatch):
    seen = []
    monkeypatch.setattr(supabase, "ask_info", lambda *a: seen.append(a) or 7)
    monkeypatch.setattr(supabase, "decline", lambda *a: seen.append(a))
    base = f"/api/v1/requests/{ID}"
    assert client.post(f"{base}/ask", json={"question": "  "}, headers=AUTH).status_code == 422
    assert client.post(f"{base}/decline", json={}, headers=AUTH).status_code == 422
    assert client.post(f"{base}/ask", json={"question": "Who?"}, headers=AUTH).json() == {"info_id": 7}
    assert client.post(f"{base}/decline", json={"reason": "Too late"}, headers=AUTH).json() == {"ok": True}
    assert seen == [(ID, ID, "Who?"), (ID, ID, "Too late")]


def test_rule_becomes_409(client, monkeypatch):
    def no(*_):
        raise supabase.RuleError("over_budget")
    monkeypatch.setattr(supabase, "approve", no)
    r = client.post(APPROVE, json={}, headers=AUTH)
    assert (r.status_code, r.json()["detail"]) == (409, "over_budget")


def test_telegram_secret_and_duplicates(client, monkeypatch):
    url = "/api/v1/webhooks/telegram"
    assert client.post(url, json={"update_id": 1}).status_code == 403
    monkeypatch.setattr(supabase, "save_update", lambda *_: False)
    assert client.post(url, json={"update_id": 1}, headers=SECRET).json()["duplicate"] is True


def test_cron_secret(client, monkeypatch):
    for target, name in ((jobs, "run"), (reminders, "run"), (supabase, "close_due")):
        monkeypatch.setattr(target, name, lambda: 0)
    assert client.post("/api/v1/internal/run-jobs").status_code == 403
    assert client.post("/api/v1/internal/run-jobs", headers={"X-Cron-Secret": "test-cron-secret-1"}).status_code == 200


ORIGIN = "made-up-origin-secret-1"


@pytest.fixture
def behind_cloudflare(client, monkeypatch):
    monkeypatch.setattr(settings(), "origin_secret", ORIGIN)
    return client


@pytest.mark.parametrize("sent", [{}, {"X-Origin-Secret": ""}, {"X-Origin-Secret": "wrong"}, {"X-Origin-Secret": ORIGIN + "x"},
                                  {"X-Origin-Secret": "\xff".encode("latin-1")}])
@pytest.mark.parametrize("method, path", [("GET", "/health"), ("GET", "/docs"), ("GET", "/openapi.json"), ("HEAD", "/"),
                                          ("GET", "/api/v1/me"), ("GET", "/no-such-page")])
def test_the_render_link_is_closed(behind_cloudflare, method, path, sent):
    r = behind_cloudflare.request(method, path, headers={**AUTH, **sent})
    assert r.status_code == 403
    assert ORIGIN not in r.text + str(r.headers)


def test_the_render_link_is_closed_before_cors_answers(behind_cloudflare):
    portal = next(m for m in app.user_middleware if m.cls is CORSMiddleware).kwargs["allow_origins"][0]
    ask = {"Origin": portal, "Access-Control-Request-Method": "GET"}
    assert behind_cloudflare.options("/api/v1/me", headers=ask).status_code == 403
    r = behind_cloudflare.options("/api/v1/me", headers={**ask, "X-Origin-Secret": ORIGIN})
    assert (r.status_code, r.headers["access-control-allow-origin"]) == (200, portal)


def test_telegram_must_use_the_cloudflare_address(behind_cloudflare, monkeypatch):
    saved, done = [], []
    monkeypatch.setattr(supabase, "save_update", lambda n: saved.append(n) or True)
    monkeypatch.setattr(handlers, "handle", done.append)
    url, update = "/api/v1/webhooks/telegram", {"update_id": 1}
    assert behind_cloudflare.post(url, json=update, headers=SECRET).status_code == 403
    assert (saved, done) == ([], [])
    assert behind_cloudflare.post(url, json=update, headers={**SECRET, "X-Origin-Secret": ORIGIN}).status_code == 200
    assert (saved, done) == ([1], [update])


def test_the_header_does_not_replace_the_sign_in(behind_cloudflare):
    ours = {"X-Origin-Secret": ORIGIN}
    assert behind_cloudflare.get("/health", headers=ours).json() == {"ok": True}
    assert behind_cloudflare.post(APPROVE, json={}, headers=ours).status_code == 401
    assert behind_cloudflare.post("/api/v1/internal/run-jobs", headers=ours).status_code == 403


def test_no_origin_secret_means_no_check(client):
    assert settings().origin_secret == ""
    assert client.get("/health", headers={"X-Origin-Secret": "anything"}).status_code == 200


def start_app(monkeypatch, environment):
    """A fresh copy of the real app, because the docs are chosen when it starts."""
    monkeypatch.setattr(settings(), "environment", environment)
    return TestClient(runpy.run_module("app.main")["app"])


def test_docs_are_hidden_in_production(monkeypatch):
    live = start_app(monkeypatch, "production")
    assert [live.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404, 404, 404]
    assert live.get("/health").json() == {"ok": True}


def test_docs_are_open_in_development(monkeypatch):
    assert start_app(monkeypatch, "development").get("/docs").status_code == 200


@pytest.mark.parametrize("path", ["/api/v1", "/health"])
def test_the_main_address_says_the_backend_is_alive(client, path):
    r = client.get(path)
    assert (r.status_code, r.json()) == (200, {"ok": True})


def test_the_bare_address_shows_nothing(client):
    assert client.get("/").status_code == 404


def test_the_empty_lines_of_env_example_use_the_defaults(tmp_path, monkeypatch):
    """A copy of .env.example with only the required keys filled in must start."""
    from pathlib import Path

    from app.config import Settings
    lines = (Path(__file__).parents[1] / ".env.example").read_text()
    env = tmp_path / ".env"
    env.write_text(lines)
    for name in ("EMAIL_SMTP_PORT", "EMAIL_IMAP_HOST", "MESSENGER_GRAPH_VERSION", "AI_GATEWAY_MODEL"):
        assert f"\n{name}=\n" in lines
        monkeypatch.delenv(name, raising=False)
    made = Settings(_env_file=env)
    assert (made.email_smtp_port, made.email_imap_host, made.messenger_graph_version) == (465, "imap.gmail.com", "v23.0")
    assert made.ai_gateway_model and made.email_address == "" and made.messenger_app_secret == ""
