import pytest

from app.agent.session_context import SessionContext


def test_init_and_update():
    c = SessionContext(session_id="s1", user_id="u1")
    c.update(exercise="squat", rep_count=5)
    assert c.exercise == "squat" and c.rep_count == 5


def test_unknown_field_rejected():
    with pytest.raises(ValueError):
        SessionContext(session_id="s1").update(banana=1)


def test_serialization_roundtrip():
    c = SessionContext(session_id="s1", user_id="u1", exercise="pushup")
    c.add_turn("hello")
    d = c.to_dict()
    c2 = SessionContext.from_dict(d)
    assert c2.exercise == "pushup" and c2.conversation == ["hello"]


def test_reset_keeps_identity():
    c = SessionContext(session_id="s1", user_id="u1", exercise="squat")
    c.reset()
    assert c.session_id == "s1" and c.user_id == "u1" and c.exercise is None


def test_sessions_are_isolated():
    a = SessionContext(session_id="a"); b = SessionContext(session_id="b")
    a.update(rep_count=3); a.add_turn("x")
    assert b.rep_count is None and b.conversation == []
