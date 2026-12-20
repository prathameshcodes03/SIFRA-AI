from contextlib import asynccontextmanager
from pathlib import Path
import math
import sys

import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, field_validator

ML_MODEL_DIRECTORY = Path(__file__).resolve().parents[1]
if str(ML_MODEL_DIRECTORY / "src") not in sys.path:
    sys.path.insert(0, str(ML_MODEL_DIRECTORY / "src"))

from sifra_ml.inference.form_predictor import FormPredictor
from sifra_ml.features.sequence_features import (compute_pushup_sequence_features,
                                                compute_squat_sequence_features)

SQUAT_PIPELINE_PATH = ML_MODEL_DIRECTORY / "artifacts" / "squats" / "squat_xgboost_pipeline.joblib"
PUSHUP_PIPELINE_PATH = ML_MODEL_DIRECTORY / "artifacts" / "pushups" / "pushup_final_pipeline.joblib"
SEQUENCE_FRAMES = 16
SQUAT_LANDMARKS = 33
PUSHUP_LANDMARKS = 26


SUPPORTED_EXERCISES = {"squat", "pushup", "plank"}
ANGLE_FIELDS = {"knee_angle", "elbow_angle", "hip_angle", "body_angle"}
SCORE_FIELDS = {"symmetry_score", "landmark_visibility"}


class PredictionRequest(BaseModel):
    # The browser also sends derived diagnostics (knee_asymmetry, hip_asymmetry).
    # They must be ignored, never rejected, so adding telemetry cannot break
    # prediction.
    model_config = ConfigDict(extra="ignore")

    exercise: str
    knee_angle: float
    elbow_angle: float
    hip_angle: float
    body_angle: float
    symmetry_score: float
    landmark_visibility: float

    @field_validator("exercise")
    @classmethod
    def validate_exercise(cls, value):
        normalized_exercise = value.strip().lower()
        if normalized_exercise not in SUPPORTED_EXERCISES:
            supported_values = ", ".join(sorted(SUPPORTED_EXERCISES))
            raise ValueError(f"Unsupported exercise. Use one of: {supported_values}.")
        return normalized_exercise

    @field_validator(*ANGLE_FIELDS)
    @classmethod
    def validate_angle(cls, value):
        if not math.isfinite(value) or not 0 <= value <= 360:
            raise ValueError("Angle values must be finite numbers between 0 and 360.")
        return value

    @field_validator(*SCORE_FIELDS)
    @classmethod
    def validate_score(cls, value):
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("Score values must be finite numbers between 0 and 1.")
        return value


@asynccontextmanager
async def model_lifespan(app):
    try:
        app.state.predictor = FormPredictor.load()
        app.state.model_load_error = None
        print("SIFRA ML model loaded successfully.")
    except Exception as error:
        app.state.predictor = None
        app.state.model_load_error = error
        print(f"SIFRA ML model failed to load: {error}")

    # Per-exercise form-quality models (correct/incorrect) are additive and
    # independent: failure here never disables the shipped /predict model.
    try:
        from form_quality_predictor import FormQualityPredictor

        form_quality_model_dir = Path(__file__).resolve().parents[1] / "models" / "production" / "form_quality_v1"
        app.state.form_quality_predictor = FormQualityPredictor.load(form_quality_model_dir)
        problems = app.state.form_quality_predictor.verify()
        app.state.form_quality_model_load_error = None if not problems else RuntimeError("; ".join(problems))
        if problems:
            print(f"SIFRA form-quality models loaded with verification issues: {problems}")
        else:
            print("SIFRA per-exercise form-quality models loaded successfully.")
    except Exception as error:
        app.state.form_quality_predictor = None
        app.state.form_quality_model_load_error = error
        print(f"SIFRA per-exercise form-quality models failed to load: {error}")

    # Sequence models (Squat XGBoost, Push-up Logistic Regression): loaded once.
    for name, path in (("squat", SQUAT_PIPELINE_PATH), ("pushup", PUSHUP_PIPELINE_PATH)):
        try:
            pipeline = joblib.load(path)
            setattr(app.state, f"{name}_pipeline", pipeline)
            setattr(app.state, f"{name}_pipeline_error", None)
            print(f"SIFRA {name} sequence pipeline loaded ({getattr(pipeline, 'n_features_in_', '?')} features).")
        except Exception as error:  # noqa: BLE001
            setattr(app.state, f"{name}_pipeline", None)
            setattr(app.state, f"{name}_pipeline_error", error)
            print(f"SIFRA {name} sequence pipeline failed to load: {error}")

    yield


from fastapi.middleware.cors import CORSMiddleware
from fastapi import Request, status
from fastapi.responses import JSONResponse
import os
import secrets

app = FastAPI(
    title="SIFRA Form Prediction API",
    version="1.0.0",
    lifespan=model_lifespan,
)


@app.exception_handler(RequestValidationError)
async def sanitized_validation_handler(request: Request, exc: RequestValidationError):
    """Return 422 without echoing raw input (which may contain NaN/Infinity)."""
    detail = [{"loc": list(e.get("loc", [])), "msg": e.get("msg", "invalid value"),
               "type": e.get("type", "value_error")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})

# The ML service is invoked by the Express backend (server-to-server), not by
# the browser directly. CORS is a browser security mechanism and is not needed
# for backend-to-backend calls. Restrict browser origins to only trusted
# frontend/backend URLs; default to allowing only localhost in development and
# no browser origins in production.
_raw_origins = os.environ.get("ML_CORS_ORIGINS", "")
if _raw_origins.strip():
    _cors_origins = [o.strip() for o in _raw_origins.split(",") if o.strip()]
else:
    # Development fallback: allow localhost. Production must set ML_CORS_ORIGINS
    # explicitly; otherwise no browser origins are allowed.
    _cors_origins = (
        ["http://localhost:5173"]
        if os.environ.get("NODE_ENV") != "production"
        else []
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-ML-Service-Secret"],
)

# Shared secret for authenticating backend-to-ML service requests.
# The Express backend sends ML_SERVICE_SECRET as X-ML-Service-Secret on every
# /predict call. Without a valid secret the service returns HTTP 401.
ML_SERVICE_SECRET = os.environ.get("ML_SERVICE_SECRET", "")


def _running_in_production() -> bool:
    """Render sets RENDER=true; explicit app env flags are honoured too."""
    return bool(
        os.environ.get("RENDER")
        or os.environ.get("RENDER_SERVICE_ID")
        or os.environ.get("NODE_ENV") == "production"
        or os.environ.get("APP_ENV") == "production"
        or os.environ.get("ML_REQUIRE_AUTH") == "1"
    )


@app.middleware("http")
async def validate_ml_service_secret(request: Request, call_next):
    # Allow CORS preflight and health checks without authentication.
    if request.method == "OPTIONS" or request.url.path == "/health":
        return await call_next(request)

    # Missing configuration is only tolerated in local development. In
    # production it must fail closed instead of silently disabling auth.
    if not ML_SERVICE_SECRET:
        if _running_in_production():
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"detail": "ML service authentication is not configured."},
            )
        return await call_next(request)

    provided = request.headers.get("x-ml-service-secret", "")
    if not secrets.compare_digest(provided, ML_SERVICE_SECRET):
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Unauthorized: invalid or missing ML service secret."},
        )

    return await call_next(request)


@app.get("/health")
def health_check():
    if app.state.predictor is None:
        raise HTTPException(
            status_code=503,
            detail="Model is unavailable. Check the API service logs.",
        )

    return {"status": "ok"}


@app.post("/predict")
def predict_form(payload: PredictionRequest):
    predictor = app.state.predictor
    if predictor is None:
        raise HTTPException(
            status_code=503,
            detail="Model is unavailable. Check the API service logs.",
        )

    try:
        prediction = predictor.predict_form(**payload.model_dump())
    except Exception as error:
        print(f"PREDICTION ERROR: {error}")
        raise HTTPException(
            status_code=500,
            detail="The form model could not complete this prediction.",
        ) from error

    response = {
        "exercise": payload.exercise,
        "prediction": str(prediction),
    }

    # Additive diagnostics. The browser never trusts confidence on its own:
    # the shipped model reports high confidence even for poses far outside its
    # training distribution (e.g. a standing squat pose returns "shallow" with
    # confidence 0.70). It is logged, not used as a gate.
    try:
        probabilities = predictor.class_probabilities(**payload.model_dump())
        if probabilities:
            label = str(prediction)
            response["confidence"] = float(probabilities.get(label, 0.0))
            response["probabilities"] = {
                key: float(value) for key, value in probabilities.items()
            }
    except Exception:
        # Diagnostics must never break a prediction.
        pass

    return response


# ---------------------------------------------------------------------------
# Per-exercise form-quality (correct / incorrect) — ADDITIVE; does not alter
# the shipped /predict contract or models. Traditional ML only.
# ---------------------------------------------------------------------------

class FormQualityPredictionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    exercise: str
    features: dict  # raw MediaPipe-derived measurements; extra keys ignored

    @field_validator("exercise")
    @classmethod
    def validate_exercise(cls, value):
        normalized = value.strip().lower()
        supported = {"squat", "plank", "lunges"}   # no pushup; no other exercises
        if normalized not in supported:
            raise ValueError("Unsupported exercise. Use one of: lunges, plank, squat.")
        return normalized


@app.post("/predict_form_quality")
def predict_form_quality(payload: FormQualityPredictionRequest):
    predictor = getattr(app.state, "form_quality_predictor", None)
    if predictor is None:
        raise HTTPException(
            status_code=503,
            detail="Form-quality models are unavailable. Check API service logs.",
        )

    try:
        result = predictor.predict_form_quality(payload.exercise, payload.features)
    except Exception as error:
        # Invalid/missing/invalid numeric features + model errors are safe 4xx/5xx;
        # never leak internals; never return a fabricated label.
        from form_quality_predictor import FormQualityError
        if isinstance(error, FormQualityError):
            raise HTTPException(status_code=422, detail=str(error)) from error
        print(f"FORM QUALITY PREDICTION ERROR: {error}")
        raise HTTPException(
            status_code=500,
            detail="The form-quality model could not complete this prediction.",
        ) from error

    # Structured response. Confidence omitted: SVC probability disabled;
    # logistic-regression scores are uncalibrated. No fabricated accuracy.
    return {
        "exercise": result["exercise"],
        "prediction": result["prediction"],   # correct | incorrect
        "form_label": result["form_label"],
        "confidence": None,
        "calibrated": False,
        "feature_columns": result["feature_columns"],
        "label_mapping": result["label_mapping"],   # incorrect=0, correct=1
        "model": result["model"],
    }


# ---------------------------------------------------------------------------
# Sequence models (Squat XGBoost, Push-up Logistic Regression)
# ---------------------------------------------------------------------------
class SequenceRequest(BaseModel):
    """16-frame sequence of landmarks: [[[x, y, ...], ...], ...]."""
    model_config = ConfigDict(extra="forbid")

    frames: list[list[list[float]]]

    @field_validator("frames")
    @classmethod
    def validate_frames(cls, value):
        if len(value) != SEQUENCE_FRAMES:
            raise ValueError(f"exactly {SEQUENCE_FRAMES} frames are required, got {len(value)}")
        n_landmarks = len(value[0])
        if n_landmarks == 0:
            raise ValueError("frames must contain landmarks")
        for i, frame in enumerate(value):
            if len(frame) != n_landmarks:
                raise ValueError(f"frame {i} has {len(frame)} landmarks, expected {n_landmarks}")
            for j, landmark in enumerate(frame):
                if len(landmark) < 2:
                    raise ValueError(f"frame {i} landmark {j} needs at least x and y")
                if not all(math.isfinite(float(c)) for c in landmark):
                    raise ValueError(f"frame {i} landmark {j} contains a non-finite value")
        return value


def _frames_to_frame_table(exercise: str, frames: list[list[list[float]]]) -> pd.DataFrame:
    rows = []
    for i, frame in enumerate(frames):
        row = {"participant_id": "live", "recording_id": "live",
               "repetition_id": "live_0", "view": "live", "frame_in_sequence": i}
        for j, landmark in enumerate(frame):
            if exercise == "squat":
                row[f"lm{j:02d}_x"], row[f"lm{j:02d}_y"] = float(landmark[0]), float(landmark[1])
            else:
                row[f"rehab_lm{j:02d}_x"], row[f"rehab_lm{j:02d}_y"] = float(landmark[0]), float(landmark[1])
        rows.append(row)
    return pd.DataFrame(rows)


def _predict_sequence(app, exercise: str, frames: list[list[list[float]]]) -> dict:
    pipeline = getattr(app.state, f"{exercise}_pipeline", None)
    if pipeline is None:
        raise HTTPException(status_code=503,
                            detail=f"The {exercise} sequence model is unavailable. Check the API service logs.")
    expected = SQUAT_LANDMARKS if exercise == "squat" else PUSHUP_LANDMARKS
    if len(frames[0]) != expected:
        raise HTTPException(status_code=422,
                            detail=f"{exercise} requires {expected} landmarks per frame, got {len(frames[0])}.")
    table = _frames_to_frame_table(exercise, frames)
    features = (compute_squat_sequence_features(table) if exercise == "squat"
                else compute_pushup_sequence_features(table))
    features = features.reindex(columns=list(pipeline.feature_names_in_))
    if features.isna().any().any():
        raise HTTPException(status_code=422,
                            detail="Feature extraction produced missing values; the sequence is not usable.")
    probabilities = pipeline.predict_proba(features)[0]
    label = int(pipeline.predict(features)[0])
    classes = list(pipeline.classes_)
    return {
        "exercise": exercise,
        "prediction": "correct" if label == 1 else "incorrect",
        "label": label,
        "label_mapping": {"0": "incorrect", "1": "correct"},
        # Probability is the model's raw predict_proba output - not calibrated.
        "probability_correct": float(probabilities[classes.index(1)]),
        "calibrated": False,
        "n_features": int(len(pipeline.feature_names_in_)),
        "model": type(pipeline.named_steps["model"]).__name__,
        "input_schema": "mediapipe33_xy_16frames" if exercise == "squat" else "rehab24_6_26joint_xy_16frames",
    }


@app.get("/model_status")
def model_status():
    """Which sequence models are loaded (no secret data)."""
    out = {}
    for name in ("squat", "pushup"):
        pipeline = getattr(app.state, f"{name}_pipeline", None)
        out[name] = {"loaded": pipeline is not None,
                     "n_features": int(len(pipeline.feature_names_in_)) if pipeline is not None else None,
                     "error": str(getattr(app.state, f"{name}_pipeline_error", "") or "")}
    return out


@app.post("/predict_squat_sequence")
def predict_squat_sequence(payload: SequenceRequest):
    """Squat form from 16 frames of MediaPipe-33 (x, y[, z, visibility])."""
    return _predict_sequence(app, "squat", payload.frames)


@app.post("/predict_pushup_sequence")
def predict_pushup_sequence(payload: SequenceRequest):
    """Push-up form from 16 frames of the REHAB24-6 26-joint x,y schema.

    Live MediaPipe-33 landmarks are NOT accepted: the model was trained on the
    26-joint REHAB24-6 skeleton and no verified MP33 -> 26-joint mapping exists.
    """
    return _predict_sequence(app, "pushup", payload.frames)
