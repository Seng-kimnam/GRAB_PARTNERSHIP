"""After a request is sent the bot is silent, and staff answer (D-75, D-76). No real services are called."""
import pytest

from app.channels import conversation
from app.channels.conversation import is_thanks, is_yes


@pytest.fixture
def chat(monkeypatch):
    saved, said, requests = [], [], [{"status": "submitted"}]
    store = conversation.store
    monkeypatch.setattr(store, "get_or_create_conversation", lambda _: {"step": "menu"})
    monkeypatch.setattr(store, "get_open_draft", lambda _: None)
    monkeypatch.setattr(store, "has_proposals", lambda _: True)
    monkeypatch.setattr(store, "get_organizer_by_id", lambda _: {})
    monkeypatch.setattr(store, "list_requests_for_organizer", lambda _: requests)
    monkeypatch.setattr(store, "save_message", lambda **m: saved.append((m["body"], m.get("needs_reply", False))))
    monkeypatch.setattr(conversation, "say", lambda _, text: said.append(text))
    return saved, said, requests


@pytest.mark.parametrize("text", [
    "Thank you for your response.", "Thanks!", "Thank you so much for your quick reply", "Many thanks", "THX", "Thank you! Thanks again!",
    "Thank you. We look forward to hearing from you soon.", "Thanks for the update, I'm looking forward to your reply!"])
def test_a_thank_you_gets_no_reply_and_does_not_wait(chat, text):
    saved, said, _ = chat
    conversation.handle_text("o1", text)
    assert saved == [(text, False)] and said == []


@pytest.mark.parametrize("text", [
    "Thank you, when will you decide?", "Thanks, but we need $500 more", "Thank you for your offer, we accept", "Ok, thank you",
    "Thank you for nothing", "Yes", "Can we add a booth?"])
def test_anything_more_waits_for_staff_and_gets_no_reply(chat, text):
    saved, said, _ = chat
    conversation.handle_text("o1", text)
    assert saved == [(text, True)] and said == []


@pytest.mark.parametrize("status", ["info", "offered", "in_discussion"])
def test_while_we_wait_for_their_answer_staff_read_every_word(chat, status):
    saved, said, requests = chat
    requests.append({"status": status})
    conversation.handle_text("o1", "Thank you")
    assert saved == [("Thank you", True)] and said == []


def test_the_signature_does_not_count_but_a_file_does(chat):
    saved, said, _ = chat
    conversation.handle_text("o1", "Hi,\nThank you!\nBest regards,\nDara", answer="Thank you!")
    assert saved[-1][1] is False and said == []
    conversation.handle_text("o1", "Thank you!\n\n[file]", answer="Thank you!")
    assert saved[-1][1] is True and said == []


def test_a_long_text_is_quick():
    assert is_thanks("thank you " * 400) is True and is_thanks("thank you " * 400 + "x") is False


@pytest.mark.parametrize("text", ["Yes, it is correct.", "Yes, that's right!", "Yep, all good, thanks", "Correct", "It's correct", "I confirm",
                                  "Everything is correct", "Yes please", "OK, please send it", "Yes, looks good"])
def test_a_clear_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["Yes, but change the date", "It is not correct", "Is it correct?", "Yes?", "No", "Thank you", "Not good", "Looks good",
                                  "The date is correct", "Yes it is correct but the venue is wrong", "Don't send it", ""])
def test_not_a_clear_yes(text):
    assert not is_yes(text)
