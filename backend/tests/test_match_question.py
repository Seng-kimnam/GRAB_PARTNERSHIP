"""Choosing a saved answer (AI1 task 2.1, test cases 7.1 to 7.4, 7.20 to 7.25, 10.13). A fake Gemini, no real call."""
import json
from types import SimpleNamespace

import pytest

from app.ai import match_question as mq
from app.ai.match_question import Match, match_question

ANSWERS = [{"id": 1, "question": "How long does a review take?", "answer": "About 5 working days.", "other_words": "wait"},
           {"id": 2, "question": "Can I send a Word file?", "answer": "Please send a PDF.", "other_words": ""}]


@pytest.fixture
def gemini(monkeypatch):
    fake = SimpleNamespace(answer=Match(label="answered", answer_ids=[1]), prompts=[])

    def ask(prompt):
        fake.prompts.append(prompt)
        if isinstance(fake.answer, Exception):
            raise fake.answer
        return fake.answer
    monkeypatch.setattr(mq, "_ask_gemini", ask)
    monkeypatch.setattr(mq, "settings", lambda: SimpleNamespace(gemini_api_key="test"))
    return fake


def test_a_saved_answer(gemini):
    assert match_question("How long do you take?", ANSWERS) == {"label": "answered", "answer_ids": [1]}


def test_only_the_question_and_the_answers_go_to_gemini(gemini):
    match_question("How long?", ANSWERS)
    sent = json.loads(gemini.prompts[0])
    assert set(sent) == {"question", "saved_answers"} and [a["id"] for a in sent["saved_answers"]] == [1, 2]


@pytest.mark.parametrize("label", ["offer", "decision", "other_grab", "off_topic", "about_bot", "unknown"])
def test_a_label_has_no_answer_ids(gemini, label):
    gemini.answer = Match(label=label, answer_ids=[1])
    assert match_question("x", ANSWERS) == {"label": label, "answer_ids": []}


def test_partly_keeps_each_id_once(gemini):
    gemini.answer = Match(label="partly", answer_ids=[2, 2])
    assert match_question("Word file, and the date?", ANSWERS) == {"label": "partly", "answer_ids": [2]}


@pytest.mark.parametrize("answer", [Match(label="answered", answer_ids=[99]), Match(label="answered", answer_ids=[]),
                                    TimeoutError(), ValueError("bad json")])
def test_anything_wrong_is_unknown(gemini, answer):
    gemini.answer = answer
    assert match_question("x", ANSWERS) == {"label": "unknown", "answer_ids": []}


def test_no_key_is_unknown_without_a_call(gemini, monkeypatch):
    monkeypatch.setattr(mq, "settings", lambda: SimpleNamespace(gemini_api_key=""))
    assert match_question("x", ANSWERS) == {"label": "unknown", "answer_ids": []} and gemini.prompts == []


def test_it_stops_after_8_seconds():
    assert mq.TIMEOUT_MS == 8_000


def test_the_bot_reads_the_result():
    from app.bot.faq_flow import read_match_result
    assert read_match_result({"label": "answered", "answer_ids": [1]}, {1, 2}) == ("answered", [1])
