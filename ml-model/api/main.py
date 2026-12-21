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
from sifra_ml.features.pushup_mp33 import compute_pushup_mp33_sequence_features

SQUAT_PIPELINE_PATH = ML_MODEL_DIRECTORY / "artifacts" / "squats" / "squat_xgboost_pipeline.joblib"
PUSHUP_PIPELINE_PATH = ML_MODEL_DIRECTORY / "artifacts" / "pushups" / "pushup_final_pipeline.joblib"
PUSHUP_MP33_PIPELINE_PATH = ML_MODEL_DIRECTORY / "artifacts" / "pushups" / "pushup_mp33_pipeline.joblib"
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

    # Separate MediaPipe-common-13 Push-up model. Additive: a failure here never
    # disables the original REHAB24-6 model above.
    try:
        app.state.pushup_mp33_pipeline = joblib.load(PUSHUP_MP33_PIPELINE_PATH)
        app.state.pushup_mp33_pipeline_error = None
        print("SIFRA pushup_mp33 (MediaPipe common-13) pipeline loaded "
              f"({getattr(app.state.pushup_mp33_pipeline, 'n_features_in_', '?')} features).")
    except Exception as error:  # noqa: BLE001
        app.state.pushup_mp33_pipeline = None
        app.state.pushup_mp33_pipeline_error = error
        print(f"SIFRA pushup_mp33 pipeline failed to load: {error}")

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
# Bound sequence/JSON payloads so a caller cannot exhaust memory with a huge body.
MAX_REQUEST_BYTES = int(os.environ.get("ML_MAX_REQUEST_BYTES", "1048576"))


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


@app.middleware("http")
async def limit_request_body(request: Request, call_next):
    """Reject oversized JSON payloads before they reach inference."""
    length = request.headers.get("content-length")
    if length is not None:
        try:
            size = int(length)
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length."})
        if size > MAX_REQUEST_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": "Request body too large."},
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


def _mediapipe_frames_to_frame_table(frames: list[list[list[float]]]) -> pd.DataFrame:
    """MediaPipe-33 x/y table for the separate common-13 Push-up model."""
    rows = []
    for i, frame in enumerate(frames):
        row = {"participant_id": "live", "recording_id": "live",
               "repetition_id": "live_0", "view": "live", "frame_in_sequence": i}
        for j, landmark in enumerate(frame):
            row[f"lm{j:02d}_x"], row[f"lm{j:02d}_y"] = float(landmark[0]), float(landmark[1])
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
    mp33 = getattr(app.state, "pushup_mp33_pipeline", None)
    out["pushup_mp33"] = {
        "loaded": mp33 is not None,
        "n_features": int(len(mp33.feature_names_in_)) if mp33 is not None else None,
        "input_schema": "mediapipe33_common13_xy_16frames",
        "cross_domain": True,
        "error": str(getattr(app.state, "pushup_mp33_pipeline_error", "") or ""),
    }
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


@app.post("/predict_pushup_mp33_sequence")
def predict_pushup_mp33_sequence(payload: SequenceRequest):
    """Push-up form from 16 MediaPipe-33 frames using the separate common-13 model.

    This is NOT the original 26-joint classifier. It uses only the 13 landmarks
    MediaPipe genuinely provides and a separately trained artifact.
    """
    pipeline = getattr(app.state, "pushup_mp33_pipeline", None)
    if pipeline is None:
        raise HTTPException(
            status_code=503,
            detail="The MediaPipe Push-up model is unavailable. Check the API service logs.",
        )
    if len(payload.frames[0]) != 33:
        raise HTTPException(
            status_code=422,
            detail=f"pushup_mp33 requires 33 MediaPipe landmarks per frame, got {len(payload.frames[0])}.",
        )

    table = _mediapipe_frames_to_frame_table(payload.frames)
    features = compute_pushup_mp33_sequence_features(table)
    features = features.reindex(columns=list(pipeline.feature_names_in_))
    if features.isna().any().any():
        raise HTTPException(
            status_code=422,
            detail="Feature extraction produced missing values; the sequence is not usable.",
        )

    probabilities = pipeline.predict_proba(features)[0]
    label = int(pipeline.predict(features)[0])
    classes = list(pipeline.classes_)
    return {
        "exercise": "pushup",
        "prediction": "correct" if label == 1 else "incorrect",
        "label": label,
        "label_mapping": {"0": "incorrect", "1": "correct"},
        # Raw predict_proba, not calibrated.
        "probability_correct": float(probabilities[classes.index(1)]),
        "calibrated": False,
        "n_features": int(len(pipeline.feature_names_in_)),
        "model": type(pipeline.named_steps["model"]).__name__,
        "input_schema": "mediapipe33_common13_xy_16frames",
        "source_training_schema": "rehab24_6_26joint_xy_16frames",
        "cross_domain": True,
    }
