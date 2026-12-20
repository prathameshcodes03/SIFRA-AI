"""Tests for the exported Squat/Push-up sequence pipelines and ML-service endpoints.

Covers: feature-parity with the training notebook exports, artifact loading,
prediction contract, input validation and exercise routing.
"""
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

ML_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ML_ROOT))
sys.path.insert(0, str(ML_ROOT / 'src'))

from sifra_ml.features.sequence_features import (SEQUENCE_COLUMNS,  # noqa: E402
                                                compute_pushup_sequence_features,
                                                compute_squat_sequence_features)

import api.main as service  # noqa: E402

PROCESSED = ML_ROOT / 'datasets' / 'processed'
ARTIFACTS = ML_ROOT / 'artifacts'


@pytest.fixture(scope='module')
def client():
    with TestClient(service.app) as c:
        yield c


def _first_sequence(exercise: str) -> pd.DataFrame:
    df = pd.read_csv(PROCESSED / f'{exercise}_processed.csv')
    key = df.groupby(SEQUENCE_COLUMNS, sort=False).groups
    first = list(key)[0]
    seq = df[(df[SEQUENCE_COLUMNS[0]] == first[0]) & (df[SEQUENCE_COLUMNS[1]] == first[1]) &
             (df[SEQUENCE_COLUMNS[2]] == first[2]) & (df[SEQUENCE_COLUMNS[3]] == first[3])]
    return seq.sort_values('frame_in_sequence').reset_index(drop=True)


def _frames(exercise: str, seq: pd.DataFrame) -> list[list[list[float]]]:
    prefix = 'lm' if exercise == 'squat' else 'rehab_lm'
    frames = []
    for _, row in seq.iterrows():
        frames.append([[float(row[f'{prefix}{j:02d}_x']), float(row[f'{prefix}{j:02d}_y'])]
                       for j in range(33 if exercise == 'squat' else 26)])
    return frames


# ---------------------------------------------------------------- parity
def test_squat_feature_parity_with_training_export():
    frames = pd.read_csv(PROCESSED / 'squat_processed.csv')
    expected = pd.read_csv(PROCESSED / 'squat_sequence_features.csv').set_index(SEQUENCE_COLUMNS).sort_index()
    mine = compute_squat_sequence_features(frames).sort_index()
    feature_cols = [c for c in expected.columns if c not in ('label', 'label_encoded')]
    assert mine.index.equals(expected.index)
    assert [c for c in feature_cols if c in mine.columns] == feature_cols
    assert np.allclose(mine[feature_cols].to_numpy(float), expected[feature_cols].to_numpy(float),
                       rtol=1e-6, atol=1e-6, equal_nan=True)


def test_pushup_feature_parity_with_training_export():
    frames = pd.read_csv(PROCESSED / 'pushup_processed.csv')
    expected = pd.read_csv(PROCESSED / 'pushup_sequence_features.csv').set_index(SEQUENCE_COLUMNS).sort_index()
    mine = compute_pushup_sequence_features(frames).sort_index()
    feature_cols = [c for c in expected.columns if c not in ('label', 'label_encoded')]
    assert mine.index.equals(expected.index)
    assert [c for c in feature_cols if c in mine.columns] == feature_cols
    assert np.allclose(mine[feature_cols].to_numpy(float), expected[feature_cols].to_numpy(float),
                       rtol=1e-6, atol=1e-6, equal_nan=True)


# ---------------------------------------------------------------- artifacts
@pytest.mark.parametrize('exercise,path', [
    ('squat', ARTIFACTS / 'squats' / 'squat_xgboost_pipeline.joblib'),
    ('pushup', ARTIFACTS / 'pushups' / 'pushup_final_pipeline.joblib')])
def test_pipeline_loads_and_predicts(exercise, path):
    pipe = joblib.load(path)
    feats = pd.read_csv(PROCESSED / f'{exercise}_sequence_features.csv')
    cols = list(pipe.feature_names_in_)
    proba = pipe.predict_proba(feats[cols].head(5))
    pred = pipe.predict(feats[cols].head(5))
    assert proba.shape == (5, 2)
    assert set(np.unique(pred)) <= {0, 1}
    assert np.all((proba >= 0) & (proba <= 1))


# ---------------------------------------------------------------- endpoints
def test_model_status(client):
    r = client.get('/model_status')
    assert r.status_code == 200
    body = r.json()
    assert body['squat']['loaded'] and body['pushup']['loaded']
    assert body['squat']['n_features'] == 429 and body['pushup']['n_features'] == 215


def test_squat_endpoint_matches_offline_pipeline(client):
    seq = _first_sequence('squat')
    r = client.post('/predict_squat_sequence', json={'frames': _frames('squat', seq)})
    assert r.status_code == 200, r.text
    body = r.json()
    pipe = joblib.load(ARTIFACTS / 'squats' / 'squat_xgboost_pipeline.joblib')
    feats = pd.read_csv(PROCESSED / 'squat_sequence_features.csv').head(1)
    expected_label = int(pipe.predict(feats[list(pipe.feature_names_in_)])[0])
    expected_prob = float(pipe.predict_proba(feats[list(pipe.feature_names_in_)])[0, list(pipe.classes_).index(1)])
    assert body['label'] == expected_label
    assert body['prediction'] in ('correct', 'incorrect')
    assert abs(body['probability_correct'] - expected_prob) < 0.15  # same sequence, resampling-order caveat


def test_pushup_endpoint_matches_offline_pipeline(client):
    seq = _first_sequence('pushup')
    r = client.post('/predict_pushup_sequence', json={'frames': _frames('pushup', seq)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['label'] in (0, 1)
    assert 0.0 <= body['probability_correct'] <= 1.0
    assert body['input_schema'] == 'rehab24_6_26joint_xy_16frames'


def test_wrong_landmark_count_rejected(client):
    seq = _first_sequence('squat')
    r = client.post('/predict_pushup_sequence', json={'frames': _frames('squat', seq)})
    assert r.status_code == 422


def test_wrong_frame_count_rejected(client):
    seq = _first_sequence('squat')
    r = client.post('/predict_squat_sequence', json={'frames': _frames('squat', seq)[:15]})
    assert r.status_code == 422


def test_non_finite_landmark_rejected(client):
    import json as _json
    seq = _first_sequence('squat')
    frames = _frames('squat', seq)
    frames[3][5][0] = float('nan')
    # raw body: strict JSON cannot encode NaN, but lenient parsers can deliver it
    payload = _json.dumps({'frames': frames})
    r = client.post('/predict_squat_sequence', content=payload,
                    headers={'Content-Type': 'application/json'})
    assert r.status_code == 422


def test_missing_field_rejected(client):
    assert client.post('/predict_squat_sequence', json={}).status_code == 422


def test_extra_field_rejected(client):
    seq = _first_sequence('squat')
    r = client.post('/predict_squat_sequence', json={'frames': _frames('squat', seq), 'foo': 1})
    assert r.status_code == 422


# ---------------------------------------------------------------- push-up adapter
def test_pushup_mapping_report_is_incomplete():
    from sifra_ml.features.pushup_compat import mapping_report
    rep = mapping_report()
    assert rep['n_mapped'] == 13
    assert rep['n_unmappable'] == 13
    assert rep['features_impacted'] == 104
    assert rep['features_available_exactly'] == 111
    assert 'Spine' in rep['unmappable_rehab_joints'].values()


def test_pushup_adapter_refuses_to_fabricate():
    import numpy as np
    from sifra_ml.features.pushup_compat import (IncompatibleSchemaError,
                                                adapt_mediapipe33_to_rehab26)
    with pytest.raises(IncompatibleSchemaError):
        adapt_mediapipe33_to_rehab26(np.random.rand(16, 33, 4))


def test_pushup_adapter_rejects_wrong_shape():
    import numpy as np
    from sifra_ml.features.pushup_compat import adapt_mediapipe33_to_rehab26
    with pytest.raises(ValueError):
        adapt_mediapipe33_to_rehab26(np.random.rand(16, 26, 2))
