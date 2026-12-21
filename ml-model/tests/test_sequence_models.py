"""Tests for the exported Squat/Push-up sequence pipelines and ML-service endpoints.

Deterministic synthetic fixtures keep this suite runnable in a clean CI
checkout. The training-data feature-parity checks remain as optional local
integration tests because the processed datasets are gitignored.
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from sifra_ml.features.sequence_features import (
    SEQUENCE_COLUMNS,
    compute_pushup_sequence_features,
    compute_squat_sequence_features,
)
from sifra_ml.features.pushup_mp33 import compute_pushup_mp33_sequence_features

import api.main as service  # noqa: E402

ML_ROOT = Path(__file__).resolve().parent.parent
PROCESSED = ML_ROOT / "datasets" / "processed"
ARTIFACTS = ML_ROOT / "artifacts"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="module")
def client():
    with TestClient(service.app) as c:
        yield c


def _fixture_frames(exercise: str) -> list:
    name = "synthetic_squat_frames.json" if exercise == "squat" else "synthetic_pushup_frames.json"
    return json.loads((FIXTURES / name).read_text())["frames"]


def _fixture_features(exercise: str) -> pd.DataFrame:
    frames = _fixture_frames(exercise)
    prefix = "lm" if exercise == "squat" else "rehab_lm"
    rows = []
    for t, frame in enumerate(frames):
        row = {"participant_id": "SYNTH", "recording_id": f"SYNTH_{exercise}",
               "repetition_id": "r1", "view": "front", "frame_in_sequence": t}
        for j, landmark in enumerate(frame):
            row[f"{prefix}{j:02d}_x"] = float(landmark[0])
            row[f"{prefix}{j:02d}_y"] = float(landmark[1])
        rows.append(row)
    table = pd.DataFrame(rows)
    return (compute_squat_sequence_features(table) if exercise == "squat"
            else compute_pushup_sequence_features(table))


def _golden(exercise: str) -> dict:
    name = ("synthetic_squat_expected_features.json" if exercise == "squat"
            else "synthetic_pushup_expected_features.json")
    return json.loads((FIXTURES / name).read_text())["features"]


# ---------------------------------------------------------------- fixtures
@pytest.mark.parametrize("exercise", ["squat", "pushup"])
def test_fixture_feature_parity(exercise):
    """Golden regression values from deterministic synthetic landmarks."""
    mine = _fixture_features(exercise).iloc[0]
    expected = _golden(exercise)
    assert set(mine.index) == set(expected)
    for name, value in expected.items():
        assert mine[name] == pytest.approx(value, rel=1e-9, abs=1e-9), name


@pytest.mark.parametrize("exercise", ["squat", "pushup"])
def test_fixture_schema_is_synthetic_and_complete(exercise):
    payload = json.loads((FIXTURES / f"synthetic_{exercise}_frames.json").read_text())
    assert payload["synthetic"] is True
    assert "not participant data" in payload["provenance"]
    assert len(payload["frames"]) == 16
    assert len(payload["frames"][0]) == (33 if exercise == "squat" else 26)


# ------------------------------------------------- parity (optional, local)
@pytest.mark.skipif(not PROCESSED.exists(), reason="optional integration: local training datasets are gitignored")
def test_squat_feature_parity_with_training_export():
    frames = pd.read_csv(PROCESSED / "squat_processed.csv")
    expected = pd.read_csv(PROCESSED / "squat_sequence_features.csv").set_index(SEQUENCE_COLUMNS).sort_index()
    mine = compute_squat_sequence_features(frames).sort_index()
    feature_cols = [c for c in expected.columns if c not in ("label", "label_encoded")]
    assert mine.index.equals(expected.index)
    assert [c for c in feature_cols if c in mine.columns] == feature_cols
    assert np.allclose(mine[feature_cols].to_numpy(float), expected[feature_cols].to_numpy(float),
                       rtol=1e-6, atol=1e-6, equal_nan=True)


@pytest.mark.skipif(not PROCESSED.exists(), reason="optional integration: local training datasets are gitignored")
def test_pushup_feature_parity_with_training_export():
    frames = pd.read_csv(PROCESSED / "pushup_processed.csv")
    expected = pd.read_csv(PROCESSED / "pushup_sequence_features.csv").set_index(SEQUENCE_COLUMNS).sort_index()
    mine = compute_pushup_sequence_features(frames).sort_index()
    feature_cols = [c for c in expected.columns if c not in ("label", "label_encoded")]
    assert mine.index.equals(expected.index)
    assert [c for c in feature_cols if c in mine.columns] == feature_cols
    assert np.allclose(mine[feature_cols].to_numpy(float), expected[feature_cols].to_numpy(float),
                       rtol=1e-6, atol=1e-6, equal_nan=True)


# ---------------------------------------------------------------- artifacts
@pytest.mark.parametrize("exercise,path", [
    ("squat", ARTIFACTS / "squats" / "squat_xgboost_pipeline.joblib"),
    ("pushup", ARTIFACTS / "pushups" / "pushup_final_pipeline.joblib"),
])
def test_pipeline_loads_and_predicts(exercise, path):
    pipe = joblib.load(path)
    features = _fixture_features(exercise)
    columns = list(pipe.feature_names_in_)
    assert list(features.columns) == columns, "feature ordering must match the artifact"
    proba = pipe.predict_proba(features[columns])
    pred = pipe.predict(features[columns])
    assert proba.shape == (1, 2)
    assert set(np.unique(pred)) <= {0, 1}
    assert np.all((proba >= 0) & (proba <= 1))


@pytest.mark.parametrize("exercise,metadata_path", [
    ("squat", ARTIFACTS / "squats" / "squat_model_metadata.json"),
    ("pushup", ARTIFACTS / "pushups" / "pushup_model_metadata.json"),
])
def test_metadata_matches_artifact(exercise, metadata_path):
    metadata = json.loads(metadata_path.read_text())
    pipe = joblib.load(
        ARTIFACTS / ("squats" if exercise == "squat" else "pushups")
        / ("squat_xgboost_pipeline.joblib" if exercise == "squat" else "pushup_final_pipeline.joblib")
    )
    expected = metadata.get("feature_columns") or metadata.get("input_features")
    assert len(expected) == pipe.n_features_in_
    assert list(expected) == list(pipe.feature_names_in_)


# ---------------------------------------------------------------- endpoints
def test_model_status(client):
    r = client.get("/model_status")
    assert r.status_code == 200
    body = r.json()
    assert body["squat"]["loaded"] and body["pushup"]["loaded"]
    assert body["squat"]["n_features"] == 429 and body["pushup"]["n_features"] == 215
    assert body["pushup_mp33"]["loaded"]
    assert body["pushup_mp33"]["n_features"] == 111
    assert body["pushup_mp33"]["cross_domain"] is True


def test_squat_endpoint_matches_offline_pipeline(client):
    frames = _fixture_frames("squat")
    r = client.post("/predict_squat_sequence", json={"frames": frames})
    assert r.status_code == 200, r.text
    body = r.json()
    pipe = joblib.load(ARTIFACTS / "squats" / "squat_xgboost_pipeline.joblib")
    features = _fixture_features("squat")[list(pipe.feature_names_in_)]
    expected_label = int(pipe.predict(features)[0])
    expected_prob = float(pipe.predict_proba(features)[0, list(pipe.classes_).index(1)])
    assert body["label"] == expected_label
    assert body["prediction"] in ("correct", "incorrect")
    assert body["probability_correct"] == pytest.approx(expected_prob, abs=1e-6)
    assert body["calibrated"] is False
    assert body["input_schema"] == "mediapipe33_xy_16frames"


def test_pushup_endpoint_matches_offline_pipeline(client):
    frames = _fixture_frames("pushup")
    r = client.post("/predict_pushup_sequence", json={"frames": frames})
    assert r.status_code == 200, r.text
    body = r.json()
    pipe = joblib.load(ARTIFACTS / "pushups" / "pushup_final_pipeline.joblib")
    features = _fixture_features("pushup")[list(pipe.feature_names_in_)]
    expected_label = int(pipe.predict(features)[0])
    expected_prob = float(pipe.predict_proba(features)[0, list(pipe.classes_).index(1)])
    assert body["label"] == expected_label
    assert body["probability_correct"] == pytest.approx(expected_prob, abs=1e-6)
    assert body["calibrated"] is False
    assert body["input_schema"] == "rehab24_6_26joint_xy_16frames"


def test_wrong_landmark_count_rejected(client):
    r = client.post("/predict_pushup_sequence", json={"frames": _fixture_frames("squat")})
    assert r.status_code == 422


def test_pushup_mp33_endpoint_matches_separate_artifact(client):
    frames = _fixture_frames("squat")  # generic MediaPipe-33 frames
    r = client.post("/predict_pushup_mp33_sequence", json={"frames": frames})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["exercise"] == "pushup"
    assert body["input_schema"] == "mediapipe33_common13_xy_16frames"
    assert body["source_training_schema"] == "rehab24_6_26joint_xy_16frames"
    assert body["cross_domain"] is True
    assert body["calibrated"] is False
    assert body["n_features"] == 111

    pipe = joblib.load(ARTIFACTS / "pushups" / "pushup_mp33_pipeline.joblib")
    rows = []
    for t, frame in enumerate(frames):
        row = {"participant_id": "SYNTH", "recording_id": "SYNTH", "repetition_id": "r1",
               "view": "front", "frame_in_sequence": t}
        for j, landmark in enumerate(frame):
            row[f"lm{j:02d}_x"], row[f"lm{j:02d}_y"] = landmark[0], landmark[1]
        rows.append(row)
    features = compute_pushup_mp33_sequence_features(pd.DataFrame(rows))[list(pipe.feature_names_in_)]
    expected_label = int(pipe.predict(features)[0])
    expected_prob = float(pipe.predict_proba(features)[0, list(pipe.classes_).index(1)])
    assert body["label"] == expected_label
    assert body["probability_correct"] == pytest.approx(expected_prob, abs=1e-6)


def test_pushup_mp33_rejects_26_joint_input(client):
    r = client.post("/predict_pushup_mp33_sequence", json={"frames": _fixture_frames("pushup")})
    assert r.status_code == 422


def test_wrong_frame_count_rejected(client):
    r = client.post("/predict_squat_sequence", json={"frames": _fixture_frames("squat")[:15]})
    assert r.status_code == 422


def test_non_finite_landmark_rejected(client):
    frames = _fixture_frames("squat")
    frames[3][5][0] = float("nan")
    payload = json.dumps({"frames": frames})
    r = client.post("/predict_squat_sequence", content=payload,
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 422


def test_missing_field_rejected(client):
    assert client.post("/predict_squat_sequence", json={}).status_code == 422


def test_extra_field_rejected(client):
    r = client.post("/predict_squat_sequence",
                    json={"frames": _fixture_frames("squat"), "foo": 1})
    assert r.status_code == 422


# ---------------------------------------------------------------- push-up adapter
def test_pushup_mapping_report_is_incomplete():
    from sifra_ml.features.pushup_compat import mapping_report
    rep = mapping_report()
    assert rep["n_mapped"] == 13
    assert rep["n_unmappable"] == 13
    assert rep["features_impacted"] == 104
    assert rep["features_available_exactly"] == 111
    assert "Spine" in rep["unmappable_rehab_joints"].values()


def test_pushup_adapter_refuses_to_fabricate():
    from sifra_ml.features.pushup_compat import (
        IncompatibleSchemaError,
        adapt_mediapipe33_to_rehab26,
    )
    with pytest.raises(IncompatibleSchemaError):
        adapt_mediapipe33_to_rehab26(np.random.default_rng(0).random((16, 33, 4)))


def test_pushup_adapter_rejects_wrong_shape():
    from sifra_ml.features.pushup_compat import adapt_mediapipe33_to_rehab26
    with pytest.raises(ValueError):
        adapt_mediapipe33_to_rehab26(np.random.default_rng(0).random((16, 26, 2)))
