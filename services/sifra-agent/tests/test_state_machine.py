import pytest

from app.agent.state_machine import InvalidTransition, Stage, WorkoutStateMachine


def _active():
    m = WorkoutStateMachine()
    m.transition(Stage.GREETING); m.transition(Stage.WORKOUT_SETUP)
    m.transition(Stage.WARMUP); m.transition(Stage.EXERCISE_ACTIVE)
    return m


def test_valid_sequence():
    m = _active()
    assert m.stage is Stage.EXERCISE_ACTIVE
    assert m.history[:3] == [Stage.IDLE, Stage.GREETING, Stage.WORKOUT_SETUP]


def test_invalid_transition_rejected():
    m = WorkoutStateMachine()
    with pytest.raises(InvalidTransition):
        m.transition(Stage.COMPLETED)


def test_duplicate_transition_rejected():
    m = _active()
    with pytest.raises(InvalidTransition):
        m.transition(Stage.EXERCISE_ACTIVE)


def test_pause_and_resume():
    m = _active()
    m.pause(); assert m.stage is Stage.PAUSED
    m.resume(); assert m.stage is Stage.EXERCISE_ACTIVE
    with pytest.raises(InvalidTransition):
        m.resume()


def test_complete_and_cancel():
    m = _active()
    m.transition(Stage.COOLDOWN); assert m.complete() is Stage.COMPLETED
    m2 = _active(); assert m2.cancel() is Stage.CLOSED
    with pytest.raises(InvalidTransition):
        m2.transition(Stage.GREETING)


def test_error_recovery():
    m = _active(); m.fail(); assert m.stage is Stage.ERROR
    m.transition(Stage.IDLE); assert m.stage is Stage.IDLE
