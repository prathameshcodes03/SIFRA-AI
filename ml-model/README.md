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
verified against the exported feature tables. `models/production/form_quality_v1`
and its predictor could not be recovered; `/predict_form_quality` returns 503.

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
