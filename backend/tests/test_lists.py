"""/me, the request list and one request (test cases 4.2, 9.1 to 9.3). No real services are called."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import supabase
from tests.fakedb import FakeDB

AUTH = {"Authorization": "Bearer good"}
ONE = "00000000-0000-0000-0000-00000000000a"
TWO = "00000000-0000-0000-0000-00000000000b"


def request_row(rid, code, name, score, status="submitted"):
    return {"id": rid, "code": code, "name": name, "organizer_id": "o1", "file_id": "f1", "status": status,
            "status_at": "2026-12-24T00:00:00+00:00", "submitted_at": "2026-12-24T00:00:00+00:00", "event_type": "Sports",
            "city": "Phnom Penh", "venue": "Hall", "event_date": "2027-04-10", "people": 5000, "support_amount": 5000.0,
            "support_note": "", "score": score, "score_parts": None, "rules_version": None, "rule_checks": None, "advice": None,
            "contact_name": "Nary", "org_name": "Coast", "phone": "012", "agreed_amount": None, "agreed_includes": None,
            "approved_at": None}


@pytest.fixture
def client(monkeypatch):
    fake = FakeDB(
        requests=[request_row(ONE, "R1001", "Low Fair", 40), request_row(TWO, "R1002", "Coast Music", 82)],
        organizers=[{"id": "o1", "contact_name": "Nary", "org_name": "Coast", "phone": "012", "tg_chat_id": 777}],
        rules_versions=[{"version": 1, "low_score_below": 60}],
        proposal_files=[{"id": "f1", "r2_key": "secret/key.pdf", "file_name": "a.pdf", "ai_result": None}],
    )
    monkeypatch.setattr(supabase, "db", lambda: fake)
    monkeypatch.setattr(supabase, "user_id_from_token", lambda t: "s1" if t == "good" else None)
    monkeypatch.setattr(supabase, "get_staff", lambda _: {"user_id": "s1", "display_name": "Dara", "role": "reviewer", "disabled_at": None})
    monkeypatch.setattr(supabase, "budget_left", lambda: 17400.0)
    return TestClient(app)


def test_me(client):
    assert client.get("/api/v1/me", headers=AUTH).json() == {"user_id": "s1", "name": "Dara", "role": "reviewer"}


@pytest.mark.parametrize("path", ["/me", "/requests", f"/requests/{ONE}"])
def test_sign_in_is_needed(client, path):
    assert client.get("/api/v1" + path).status_code == 401


def test_list_puts_low_scores_last(client):
    body = client.get("/api/v1/requests", headers=AUTH).json()
    assert [i["code"] for i in body["items"]] == ["R1002", "R1001"]
    assert body["counts"]["submitted"] == 2 and body["counts"]["approved"] == 0
    assert set(body["items"][0]) == {"id", "code", "name", "organizer", "date", "people", "asked", "hasPackages",
                                     "status", "score", "note", "missesRule"}


def test_search_and_status(client):
    assert len(client.get("/api/v1/requests?q=coast%20music", headers=AUTH).json()["items"]) == 1
    assert client.get("/api/v1/requests?status=approved", headers=AUTH).json()["items"] == []


def test_detail_has_the_agreed_names_and_no_secrets(client):
    r = client.get(f"/api/v1/requests/{TWO}", headers=AUTH)
    assert set(r.json()) == {"id", "code", "status", "name", "type", "city", "venue", "date", "people", "asked", "note",
                             "packages", "same_pdf", "rival_app", "score", "score_parts", "score_notes", "weights", "rule_checks",
                             "advice", "fact_check", "offer", "organizer_said", "organizer", "agreed", "budget_left", "history"}
    assert "secret/key" not in r.text and "777" not in r.text


def test_staff_see_the_same_pdf_from_another_organizer(client):
    tables = supabase.db().tables
    tables["proposal_files"][0]["sha256"] = "same"
    tables["proposal_files"] += [{"id": "f2", "organizer_id": "o2", "sha256": "same"}, {"id": "f3", "organizer_id": "o3", "sha256": "other"}]
    tables["requests"][0].update(file_id="f2", organizer_id="o2", status="declined")
    tables["requests"].append({**request_row("00000000-0000-0000-0000-00000000000c", "R1003", "Other", 70), "file_id": "f3"})
    assert client.get(f"/api/v1/requests/{TWO}", headers=AUTH).json()["same_pdf"] == [{"id": ONE, "code": "R1001"}]
    assert client.get(f"/api/v1/requests/{ONE}", headers=AUTH).json()["same_pdf"] == [{"id": TWO, "code": "R1002"}]
    assert client.get("/api/v1/requests/00000000-0000-0000-0000-00000000000c", headers=AUTH).json()["same_pdf"] == []


def test_unknown_request(client):
    assert client.get("/api/v1/requests/00000000-0000-0000-0000-0000000000ff", headers=AUTH).status_code == 404


def test_detail_has_the_online_check(client, monkeypatch):
    check = {"event": {"found": False, "links": []}, "organization": None, "checked_at": "2027-02-13T09:01:00+07:00"}
    supabase.db().tables["requests"][1]["fact_check"] = check
    assert client.get(f"/api/v1/requests/{TWO}", headers=AUTH).json()["fact_check"] == check


def test_draft_is_written_and_nothing_is_sent(client, monkeypatch):
    from app.ai import draft_message
    asked = []
    monkeypatch.setattr(draft_message, "write_draft", lambda kind, request: asked.append((kind, request["id"])) or "Who will come?")
    r = client.post(f"/api/v1/requests/{TWO}/draft", json={"for": "info"}, headers=AUTH)
    assert r.json() == {"text": "Who will come?"} and asked == [("info", TWO)]
    assert supabase.db().tables.get("messages", []) == []


def test_no_good_draft_gives_null(client, monkeypatch):
    from app.ai import draft_message
    monkeypatch.setattr(draft_message, "write_draft", lambda kind, request: None)
    assert client.post(f"/api/v1/requests/{TWO}/draft", json={"for": "counter"}, headers=AUTH).json() == {"text": None}


@pytest.mark.parametrize("body", [{"for": "approve"}, {"for": "info", "amount": 5000}, {}])
def test_draft_takes_only_info_or_counter(client, body):
    assert client.post(f"/api/v1/requests/{TWO}/draft", json=body, headers=AUTH).status_code == 422


def test_draft_needs_sign_in_and_a_real_request(client):
    assert client.post(f"/api/v1/requests/{TWO}/draft", json={"for": "info"}).status_code == 401
    missing = "00000000-0000-0000-0000-0000000000ff"
    assert client.post(f"/api/v1/requests/{missing}/draft", json={"for": "info"}, headers=AUTH).status_code == 404


def test_oldest_first(client):
    supabase.db().tables["requests"][0]["score"] = 82   # no low score, so only the order counts
    codes = [i["code"] for i in client.get("/api/v1/requests?sort=oldest", headers=AUTH).json()["items"]]
    assert codes == [i["code"] for i in client.get("/api/v1/requests", headers=AUTH).json()["items"]][::-1]
