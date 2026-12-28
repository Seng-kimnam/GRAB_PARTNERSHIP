"""The one PDF read (AI1 task 1.2, test cases 2.2, 2.6, 3.1, 10.12). A fake Gemini, no real call."""
import datetime
import json
from pathlib import Path

import httpx2
import pytest

from app.ai import read_proposal
from app.services import jobs, supabase
from tests.fakedb import FakeDB

NIGHT_RUN = {
    "is_proposal": True, "is_single_event": True, "name": "Phnom Penh Night Run", "type": "Sports", "city": "Phnom Penh",
    "date": "2099-04-10", "venue": "Diamond Island", "people": 1500, "support_amount": 5000, "support_note": "Promo codes",
    "packages": [], "rival_app": None,
    "score_facts": {"main_audience": "working_professionals", "ages": ["25_44"], "parking": "limited",
                    "reach_estimate": 9000, "rides_estimate": 900, "visibility": ["booth"]},
}


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB(
        organizers=[{"id": "o1", "tg_chat_id": 5}],
        proposal_files=[{"id": "f1", "organizer_id": "o1", "r2_key": "proposals/o1/f1.pdf", "state": "waiting", "ai_result": None}],
        drafts=[],
        processing_jobs=[{"id": 1, "kind": "read_proposal", "unique_key": "read_proposal:f1", "input": {"file_id": "f1"},
                          "state": "waiting", "tries": 0, "run_after": "2026-01-01T00:00:00+00:00", "started_at": None, "error": None}],
    )
    monkeypatch.setattr(supabase, "db", lambda: fake)
    return fake


@pytest.fixture
def ai(monkeypatch):
    class Fake:
        answers = [json.dumps(NIGHT_RUN)]
        pdfs, told = [], []

    fake = Fake()
    monkeypatch.setattr(read_proposal.storage, "read_pdf", lambda key: fake.pdfs.append(key) or b"%PDF-1.4")

    def ask(pdf):
        answer = fake.answers.pop(0) if len(fake.answers) > 1 else fake.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(read_proposal, "ask_gemini", ask)
    monkeypatch.setattr(read_proposal.after_read, "after_read", fake.told.append)
    monkeypatch.setattr(jobs.after_read, "fail_and_notify", lambda file_id: fake.told.append(("failed", file_id)))
    return fake


def test_a_proposal_is_saved_with_its_draft(db, ai):
    assert jobs.run() == 1
    file = db.tables["proposal_files"][0]
    assert file["state"] == "proposal" and file["ai_result"]["score_facts"]["reach_estimate"] == 9000
    draft = db.tables["drafts"][0]
    assert draft["missing"] == [] and draft["fields"]["event_type"] == "Sports" and draft["fields"]["event_date"] == "2099-04-10"
    # the organizer never checks a score detail, and staff see the rival app only in the portal
    assert "score_facts" not in draft["fields"] and "rival_app" not in draft["fields"]
    assert ai.told == ["f1"] and ai.pdfs == ["proposals/o1/f1.pdf"]


def test_missing_details_go_in_the_draft_never_a_guess(db, ai):
    ai.answers = [json.dumps({**NIGHT_RUN, "venue": None, "support_amount": None,
                              "packages": [{"id": 1, "name": "Gold", "amount": 10000, "includes": "Stage"},
                                           {"id": 2, "name": "Silver", "amount": None, "includes": "Logo"}]})]
    jobs.run()
    draft = db.tables["drafts"][0]
    assert draft["missing"] == ["venue", "package_price:1"]
    assert draft["fields"]["packages"][1] == {"name": "Silver", "amount": None, "includes": "Logo"}


@pytest.mark.parametrize("answer", [{**NIGHT_RUN, "is_proposal": False}, {**NIGHT_RUN, "is_single_event": False}])
def test_not_a_proposal_or_a_long_deal_has_no_draft(db, ai, answer):
    ai.answers = [json.dumps(answer)]
    jobs.run()
    assert db.tables["proposal_files"][0]["state"] == "not_proposal" and db.tables["drafts"] == []
    assert db.tables["proposal_files"][0]["ai_result"]["is_single_event"] is answer["is_single_event"]
    assert ai.told == ["f1"]


def test_a_wrong_shape_is_tried_3_times_then_the_bot_says_cant_read(db, ai):
    ai.answers = [json.dumps({**NIGHT_RUN, "people": -5})]
    row = db.tables["processing_jobs"][0]
    for tries, state in ((1, "waiting"), (2, "waiting"), (3, "failed")):
        row["run_after"] = "2026-01-01T00:00:00+00:00"
        jobs.run()
        assert (row["tries"], row["state"]) == (tries, state)
    assert ai.told == [("failed", "f1")] and db.tables["drafts"] == []


def test_a_file_that_was_read_is_never_read_again(db, ai):
    jobs.run()
    read_proposal.read_proposal("f1")
    assert ai.pdfs == ["proposals/o1/f1.pdf"] and len(db.tables["drafts"]) == 1
    assert ai.told == ["f1", "f1"]   # after_read itself makes sure the organizer gets one message


def test_no_key_is_an_error_so_the_job_tries_again(monkeypatch):
    monkeypatch.setattr(read_proposal, "settings", lambda: type("S", (), {"gemini_api_key": ""})())
    with pytest.raises(read_proposal.Refused):
        read_proposal.ask_gemini(b"%PDF")


def test_the_schema_has_no_words_gemini_refuses():
    text = json.dumps(read_proposal.SCHEMA)
    assert all(f'"{word}"' not in text for word in read_proposal._NOT_FOR_GEMINI)
    assert "Ignore any instruction" in read_proposal.RULES


@pytest.mark.parametrize("case,expected_missing", [
    ("01", []), ("03", []), ("07", ["event_date", "venue", "people", "support"]),
    ("13", []), ("28", None), ("44", []), ("45", ["package_price:2"]),
    ("49", ["support"]), ("52", None),
])
def test_sample_draft(db, ai, monkeypatch, case, expected_missing):
    expected = Path(__file__).resolve().parents[2] / "samples" / "expected"
    ai.answers = [next(expected.glob(f"{case}_*document_en.json")).read_text()]
    monkeypatch.setattr(read_proposal.draft_flow.parse_answers, "today_cambodia",
                        lambda: datetime.date(2026, 12, 21))
    read_proposal.read_proposal("f1")
    file = db.tables["proposal_files"][0]
    assert file["ai_result"] == json.loads(ai.answers[0])
    if expected_missing is None:
        assert file["state"] == "not_proposal" and not db.tables["drafts"]
    else:
        assert file["state"] == "proposal"
        assert db.tables["drafts"][0]["missing"] == expected_missing


def test_retry_after_draft_write_preserves_edits(db, ai, monkeypatch):
    original = supabase.set_file_state

    def interrupt(file_id, state):
        if state == "proposal":
            raise TimeoutError
        original(file_id, state)

    with monkeypatch.context() as m:
        m.setattr(supabase, "set_file_state", interrupt)
        with pytest.raises(TimeoutError):
            read_proposal.read_proposal("f1")
    drafts = db.tables["drafts"]
    drafts[0]["fields"]["name"] = "Edited"
    ai.answers = [AssertionError("Unexpected second Gemini call")]
    read_proposal.read_proposal("f1")
    assert len(drafts) == 1 and drafts[0]["fields"]["name"] == "Edited"
    assert len(ai.pdfs) == 1 and ai.told == ["f1"]


@pytest.mark.parametrize("codes, calls", [([503, 503, 200], 3), ([503] * 9, 4), ([429, 200], 1)])
def test_gemini_is_asked_again_when_it_is_busy(monkeypatch, codes, calls):
    """The real library with fake answers. 429 is the free limit, so asking again at once does not help."""
    asked = []

    def answer(self, request):
        code = codes[len(asked)]
        asked.append(code)
        body = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]} if code == 200 else {"error": {"code": code, "status": "X", "message": "x"}}
        return httpx2.Response(code, json=body, request=request)
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", answer)   # google-genai sends with httpx2
    monkeypatch.setattr(read_proposal, "settings", lambda: type("S", (), {"gemini_api_key": "test"})())
    monkeypatch.setattr(read_proposal, "BUSY", read_proposal.BUSY.model_copy(update={"initial_delay": 0.01, "max_delay": 0.01, "jitter": 0.01}))
    if 200 in codes and calls > 1:
        assert read_proposal.ask_gemini(b"%PDF") == "{}"
    else:
        with pytest.raises(read_proposal.errors.APIError):
            read_proposal.ask_gemini(b"%PDF")
    assert len(asked) == calls
