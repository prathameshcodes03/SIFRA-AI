# SIFRA ML

Machine-learning code and research artifacts for SIFRA AI.

## Layout

```
src/sifra_ml/        reusable library (features, inference)
api/                 FastAPI service entry (deployment contract: uvicorn api.main:app)
datasets/            raw | processed sequences and exported feature tables (gitignored)
artifacts/           exported Squat/Push-up sequence pipelines + metadata
models/production/   legacy angle-based production artifacts
notebooks /          original training and feature-engineering notebooks
results/             original training/evaluation outputs
tests/               automated tests
```

`src/sifra_ml` was restored after the local deletion: `inference/form_predictor.py`
was recovered from Git history, while `features/sequence_features.py` and
`features/pushup_compat.py` were reconstructed from the training notebooks and
verified against the exported feature tables. The unrecoverable
`form_quality_v1` predictor and artifact were retired: the endpoint is removed
because no active application workflow used it.

## Push-up models

- **REHAB24-6 26-joint Logistic Regression** (`artifacts/pushups/pushup_final_pipeline.joblib`):
  the original authoritative model. Unchanged; it accepts only the 26-joint
  Motive schema and rejects MediaPipe-33.
- **MediaPipe common-13 Logistic Regression** (`artifacts/pushups/pushup_mp33_pipeline.joblib`):
  a separate live-camera model trained from the same genuine Push-up labels,
  using the 13 landmarks MediaPipe genuinely provides and the 111-feature
  schema. Participant-grouped LOPO balanced accuracy is recorded in
  `pushup_mp33_metadata.json` (about 76%). It is cross-domain (Motive training
  coordinates vs MediaPipe inference), uncalibrated and **not physically
  validated**; it does not replace the 26-joint model.

## Install

```bash
pip install -r requirements.txt
pip install -e ".[dev]"     # or: pip install -e .
```

MediaPipe extraction additionally needs a Python 3.11 environment (MediaPipe
segfaults on Python 3.13 here) with `mediapipe`, `av`, `opencv-python`, `pyarrow`.

## Run

```bash
# FastAPI ML service
uvicorn api.main:app --reload

# Tests
python -m pytest tests/ -q
```

## Deploy on Render

The existing service is `https://sifra-ai-rtho.onrender.com`.

| Setting | Value |
| --- | --- |
| Root Directory | `ml-model` |
| Runtime | Python |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn api.main:app --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/health` |
| Required env | `ML_SERVICE_SECRET` (must match the Backend) |
| Optional env | `ML_CORS_ORIGINS`, `SIFRA_MODEL_DIR` |

The exported artifacts under `artifacts/` and `models/production/` must be
present in the deployed commit (see `ARTIFACTS.sha256` for checksums). The
`datasets/` and `.venv/` directories are not deployed.


## Model and dataset policy

- `models/production/` holds shipped weights only.
- `models/research/` holds research-only weights (licenses may forbid commercial use).
- Datasets carry their license in `datasets/manifests/`; never mix research-only
  (CC BY-NC) and commercial (CC BY) data in one model.

## Custom Squat collection

The consent registry, ingestion scripts, annotation handbook and collection
reports referenced by the original workflow are **not present in this
checkout** (`scripts/` and `reports/` were never committed). The raw/processed
datasets that were collected are preserved under `datasets/`; do not regenerate
or overwrite them.
