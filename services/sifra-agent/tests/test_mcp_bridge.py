import asyncio

import pytest

from app.mcp.backend_client import BackendClient, BackendToolError
from app.mcp.dispatch import VoiceSessionGrant, parse_dispatch_metadata
from app.mcp.server import (
    fetch_current_exercise,
    fetch_latest_form_assessment,
    fetch_workout_history,
    fetch_workout_plan,
    fetch_workout_stats,
    fetch_workout_status,
)


class FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.paths = []

    async def get_json(self, path, params=None):
        self.paths.append(path)
        value = self.responses[path]
        if isinstance(value, Exception):
            raise value
        return value


WORKOUTS = {
    "workouts": [
        {"id": "w-active", "exercise": "squat", "sets": 3, "reps": 10, "completed": False},
        {"id": "w-done", "exercise": "pushup", "sets": 3, "reps": 8, "completed": True,
         "accuracy": 80, "totalPredictions": 10, "correctPredictions": 8,
         "completedAt": "2026-12-19T10:00:00.000Z"},
    ]
}


def run(coro):
    return asyncio.run(coro)


def test_workout_plan_is_compacted_and_separated():
    client = FakeClient({"/api/workouts": WORKOUTS})
    result = run(fetch_workout_plan(client))
    assert result["ok"] is True
    assert result["active_count"] == 1
    assert result["active"][0]["id"] == "w-active"
    assert result["active"][0]["reps_target"] == 10
    assert result["recent_completed"][0]["completed"] is True
    assert "live completed reps" in result["note"]


def test_workout_status_validates_id_and_calls_owner_path():
    client = FakeClient({"/api/workouts/w-1": {"workout": {"id": "w-1", "exercise": "squat"}}})
    result = run(fetch_workout_status(client, "w-1"))
    assert result["workout"]["exercise"] == "squat"
    assert client.paths == ["/api/workouts/w-1"]

    with pytest.raises(BackendToolError):
        run(fetch_workout_status(client, "../../etc/passwd"))


def test_workout_stats_and_history():
    client = FakeClient({
        "/api/workouts/stats": {"stats": {"accuracy": 75, "totalCompleted": 2}},
        "/api/workouts": WORKOUTS,
    })
    stats = run(fetch_workout_stats(client))
    assert stats["stats"]["accuracy"] == 75

    history = run(fetch_workout_history(client, limit=999))
    assert history["count"] == 1
    assert history["workouts"][0]["id"] == "w-done"


def test_current_exercise_without_link_is_honest():
    client = FakeClient({})
    result = run(fetch_current_exercise(client, None))
    assert result["available"] is False
    assert "No workout" in result["reason"]


def test_form_assessment_requires_completed_workout():
    client = FakeClient({
        "/api/workouts/w-active": {"workout": {"id": "w-active", "exercise": "squat",
                                              "completed": False}},
    })
    result = run(fetch_latest_form_assessment(client, "w-active"))
    assert result["available"] is False
    assert "not completed" in result["reason"]


def test_form_assessment_reports_persisted_counters_without_calibration():
    client = FakeClient({
        "/api/workouts/w-done": {"workout": {"id": "w-done", "exercise": "pushup",
                                            "completed": True, "accuracy": 80,
                                            "totalPredictions": 10,
                                            "correctPredictions": 8}},
    })
    result = run(fetch_latest_form_assessment(client, "w-done"))
    assert result["available"] is True
    assert result["accuracy_percent"] == 80
    assert result["total_predictions"] == 10
    assert result["calibrated"] is False
    assert "do not identify specific biomechanical faults" in result["interpretation"]


def test_form_assessment_with_no_scored_samples_is_unavailable():
    client = FakeClient({
        "/api/workouts/w-done": {"workout": {"id": "w-done", "completed": True,
                                            "accuracy": None, "total_predictions": 0}},
    })
    result = run(fetch_latest_form_assessment(client, "w-done"))
    assert result["available"] is False


def test_backend_client_rejects_arbitrary_urls_and_missing_token():
    client = BackendClient(base_url="http://127.0.0.1:3000", token="t")
    with pytest.raises(BackendToolError):
        run(client.get_json("https://evil.example/api/workouts"))
    with pytest.raises(BackendToolError):
        run(client.get_json("/api/../secret"))

    no_token = BackendClient(base_url="http://127.0.0.1:3000", token="")
    with pytest.raises(BackendToolError):
        run(no_token.get_json("/api/workouts"))


def test_dispatch_metadata_parsing_never_raises():
    grant = parse_dispatch_metadata(
        '{"user_id":"u1","agent_token":"tok","workout_id":"w-1","first_name":"Prathamesh"}'
    )
    assert grant == VoiceSessionGrant(user_id="u1", agent_token="tok", workout_id="w-1",
                                      first_name="Prathamesh")
    assert grant.public_summary()["agent_token_present"] is True
    assert "agent_token" not in grant.public_summary()
    assert "Prathamesh" not in str(grant.public_summary())  # names stay out of logs

    assert parse_dispatch_metadata(None) is None
    assert parse_dispatch_metadata("not-json") is None
    assert parse_dispatch_metadata('{"user_id":"u1"}') is None
    bad_workout = parse_dispatch_metadata(
        '{"user_id":"u1","agent_token":"tok","workout_id":"../../etc"}'
    )
    assert bad_workout.workout_id is None
