"""API contract tests for the legacy angle predictor and honest 503s.

The sequence endpoints are covered in test_sequence_models.py.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ML_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ML_ROOT))

import api.main as service  # noqa: E402

SQUAT_PAYLOAD = {
    "exercise": "squat",
    "knee_angle": 95,
    "elbow_angle": 90,
    "hip_angle": 100,
    "body_angle": 165,
    "symmetry_score": 0.95,
    "landmark_visibility": 0.98,
}


@pytest.fixture(scope="module")
def client():
    with TestClient(service.app) as test_client:
        yield test_client


def test_health_reports_loaded_model(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_legacy_predict_contract(client):
    response = client.post("/predict", json=SQUAT_PAYLOAD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["exercise"] == "squat"
    assert isinstance(body["prediction"], str) and body["prediction"]
    # Confidence is diagnostic only, never a calibrated trust signal.
    if "confidence" in body:
        assert 0.0 <= body["confidence"] <= 1.0
    if "probabilities" in body:
        assert abs(sum(body["probabilities"].values()) - 1.0) < 1e-6


def test_legacy_predict_rejects_invalid_input(client):
    bad = {**SQUAT_PAYLOAD, "exercise": "burpee"}
    assert client.post("/predict", json=bad).status_code == 422

    bad = {**SQUAT_PAYLOAD, "knee_angle": 400}
    assert client.post("/predict", json=bad).status_code == 422


@pytest.mark.parametrize(
    "angles, expected",
    [
        ((30, 20, 40, 120, 0.55, 0.60), "knees_caving"),
        ((90, 90, 100, 165, 0.95, 0.98), "correct"),
        ((150, 160, 140, 175, 0.80, 0.90), "shallow"),
    ],
)
def test_legacy_predictor_semantics_are_stable(client, angles, expected):
    """Pins the recovered predictor's labels.

    The same labels were produced under scikit-learn 1.6.1 and 1.7.2, so the
    version warning on the legacy pickle does not change predictions.
    """
    knee, elbow, hip, body, symmetry, visibility = angles
    response = client.post("/predict", json={
        "exercise": "squat",
        "knee_angle": knee,
        "elbow_angle": elbow,
        "hip_angle": hip,
        "body_angle": body,
        "symmetry_score": symmetry,
        "landmark_visibility": visibility,
    })
    assert response.status_code == 200
    assert response.json()["prediction"] == expected


def test_form_quality_endpoint_is_retired(client):
    # The original form_quality_predictor and its form_quality_v1 artifacts
    # could not be recovered, and no active application workflow calls it.
    # The dependency was retired rather than faked.
    response = client.post(
        "/predict_form_quality",
        json={"exercise": "squat", "features": {"knee_angle": 90}},
    )
    assert response.status_code == 404
    assert "/predict_form_quality" not in client.get("/openapi.json").json()["paths"]


def test_missing_secret_fails_closed_in_production(client, monkeypatch):
    import api.main as service

    monkeypatch.setattr(service, "ML_SERVICE_SECRET", "")
    monkeypatch.setenv("RENDER", "true")
    response = client.post("/predict", json=SQUAT_PAYLOAD)
    assert response.status_code == 503
    assert "authentication is not configured" in response.json()["detail"]
    # Health stays open for Render's health check.
    assert client.get("/health").status_code == 200


def test_secret_is_enforced_when_configured(client, monkeypatch):
    import api.main as service

    monkeypatch.setattr(service, "ML_SERVICE_SECRET", "expected-secret")
    assert client.post("/predict", json=SQUAT_PAYLOAD).status_code == 401
    response = client.post(
        "/predict",
        json=SQUAT_PAYLOAD,
        headers={"X-ML-Service-Secret": "expected-secret"},
    )
    assert response.status_code == 200


def test_oversized_request_is_rejected(client):
    payload = b"x" * (1048576 + 1)
    response = client.post(
        "/predict",
        content=payload,
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 413
