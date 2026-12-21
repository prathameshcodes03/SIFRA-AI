from app.agent.response_policy import ResponsePolicy
from app.agent.session_context import SessionContext
from app.safety.fitness_safety import assess


def test_markdown_and_emoji_removed():
    r = ResponsePolicy().review("**Nice work!** 💪 Keep going.")
    assert "*" not in r.text and "💪" not in r.text


def test_long_response_truncated_to_three_sentences():
    text = "One. Two. Three. Four. Five."
    r = ResponsePolicy().review(text)
    assert r.text == "One. Two. Three." and "too_long" in r.violations


def test_unsupported_rep_claim_replaced():
    ctx = SessionContext(session_id="s", rep_count=None)
    r = ResponsePolicy().review("You've completed 15 repetitions!", ctx)
    assert "unsupported_rep_claim" in r.violations
    assert "15" not in r.text


def test_supported_rep_claim_kept():
    ctx = SessionContext(session_id="s", rep_count=15)
    r = ResponsePolicy().review("You've completed 15 repetitions!", ctx)
    assert "15" in r.text and r.violations == []


def test_unsupported_form_claim_replaced():
    r = ResponsePolicy().review("Your squat form is perfect.", SessionContext(session_id="s"))
    assert "unsupported_form_claim" in r.violations


def test_safety_message_has_priority():
    r = ResponsePolicy().review("Let's do ten more!", SessionContext(session_id="s"), assess("I have sharp pain"))
    assert r.text.startswith("Stopping now")


def test_empty_response_handled():
    r = ResponsePolicy().review("   ")
    assert r.blocked and r.text
