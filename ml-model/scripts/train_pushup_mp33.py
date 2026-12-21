#!/usr/bin/env python
"""Train a separate MediaPipe-common-13 Push-up classifier.

This is NOT a replacement for the REHAB24-6 26-joint Logistic Regression model.
It reuses the genuine labelled REHAB24-6 Push-up sequences, keeps only the 13
joints that MediaPipe Pose can genuinely provide, applies the same per-frame
normalisation and the 111-feature schema used at inference, and validates with
participant-grouped splits.

Caveat: training coordinates come from OptiTrack Motive; live inference comes
from MediaPipe. The feature definitions are identical, but webcam accuracy is
not validated until physical testing.

Usage:
    python scripts/train_pushup_mp33.py --write
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ML_ROOT = Path(__file__).resolve().parents[1]
if str(ML_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ML_ROOT / "src"))

from sifra_ml.collection.pushup_dataset import split_participants  # noqa: E402
from sifra_ml.features.pushup_mp33 import (  # noqa: E402
    COMMON_LANDMARKS,
    FEATURE_NAMES,
    SCHEMA_VERSION,
    SEQUENCE_COLUMNS,
    extract_sequence_features,
)

PROCESSED = ML_ROOT / "datasets" / "processed" / "pushup_processed.csv"
ARTIFACT_DIR = ML_ROOT / "artifacts" / "pushups"
ARTIFACT_PATH = ARTIFACT_DIR / "pushup_mp33_pipeline.joblib"
METADATA_PATH = ARTIFACT_DIR / "pushup_mp33_metadata.json"

# MediaPipe common landmark index -> REHAB24-6 joint index.
REHAB_INDEX_BY_MEDIAPIPE = {
    0: 4,    # Head
    11: 6,   # LeftShoulder
    12: 11,  # RightShoulder
    13: 7,   # LeftArm
    14: 12,  # RightArm
    15: 8,   # LeftForeArm
    16: 13,  # RightForeArm
    23: 16,  # LeftUpLeg
    24: 21,  # RightUpLeg
    25: 17,  # LeftLeg
    26: 22,  # RightLeg
    27: 18,  # LeftFoot
    28: 23,  # RightFoot
}
CANDIDATES = (0.01, 0.1, 1.0)


def build_training_table(path: Path = PROCESSED) -> pd.DataFrame:
    frames = pd.read_csv(path)
    missing = [f"rehab_lm{j:02d}_{a}" for j in range(26) for a in ("x", "y")
               if f"rehab_lm{j:02d}_{a}" not in frames.columns]
    if missing:
        raise SystemExit(f"missing REHAB landmark columns: {missing[:3]}")

    rows = []
    for key, group in frames.groupby(SEQUENCE_COLUMNS, sort=False, dropna=False):
        ordered = group.sort_values("frame_in_sequence")
        if len(ordered) != 16:
            continue
        sequence = []
        for _, frame in ordered.iterrows():
            sequence.append([
                [float(frame[f"rehab_lm{REHAB_INDEX_BY_MEDIAPIPE[mp]:02d}_x"]),
                 float(frame[f"rehab_lm{REHAB_INDEX_BY_MEDIAPIPE[mp]:02d}_y"])]
                for _, mp in COMMON_LANDMARKS
            ])
        features = extract_sequence_features(sequence)
        rows.append({
            "participant_id": key[0],
            "label": int(ordered["label_encoded"].iloc[0]),
            **features,
        })
    table = pd.DataFrame(rows)
    if table.empty:
        raise SystemExit("no usable Push-up sequences found")
    return table


def metrics(y_true, y_pred) -> dict:
    return {
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "balanced_accuracy": round(float(balanced_accuracy_score(y_true, y_pred)), 4),
        "precision_macro": round(float(precision_score(y_true, y_pred, average="macro", zero_division=0)), 4),
        "recall_macro": round(float(recall_score(y_true, y_pred, average="macro", zero_division=0)), 4),
        "macro_f1": round(float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 4),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist(),
        "n": int(len(y_true)),
    }


def make_pipeline(c_value: float) -> Pipeline:
    return Pipeline([
        ("scale", StandardScaler()),
        ("model", LogisticRegression(
            C=c_value,
            class_weight="balanced",
            max_iter=5000,
            random_state=42,
        )),
    ])


def per_participant(frame: pd.DataFrame, predictions: np.ndarray) -> dict:
    out = {}
    for participant, group in frame.groupby("participant_id"):
        idx = group.index
        out[str(participant)] = metrics(group["label"].to_numpy(), predictions[idx])
    return out


def run(*, write: bool, force: bool = False) -> dict:
    table = build_training_table()
    participants = sorted(table["participant_id"].astype(str).unique())
    assignment = split_participants(participants, seed=42)
    table = table.copy()
    table["participant_id"] = table["participant_id"].astype(str)
    table["split"] = table["participant_id"].map(assignment)
    train = table[table["split"] == "train"].reset_index(drop=True)
    validation = table[table["split"] == "validation"].reset_index(drop=True)
    test = table[table["split"] == "test"].reset_index(drop=True)

    selection = []
    best = None
    for c_value in CANDIDATES:
        model = make_pipeline(c_value)
        model.fit(train[FEATURE_NAMES], train["label"])
        score = balanced_accuracy_score(validation["label"], model.predict(validation[FEATURE_NAMES]))
        selection.append({"C": c_value, "validation_balanced_accuracy": round(float(score), 4)})
        if best is None or score > best[1]:
            best = (c_value, score)
    chosen_c = best[0]

    final = make_pipeline(chosen_c)
    fit_frame = pd.concat([train, validation], ignore_index=True)
    final.fit(fit_frame[FEATURE_NAMES], fit_frame["label"])
    test_predictions = final.predict(test[FEATURE_NAMES])

    # Secondary LOPO estimate across all participants (reported, never used
    # for model selection).
    lopo_predictions = pd.Series(index=table.index, dtype=int)
    for participant in participants:
        held = table[table["participant_id"] == participant]
        rest = table[table["participant_id"] != participant]
        model = make_pipeline(chosen_c).fit(rest[FEATURE_NAMES], rest["label"])
        lopo_predictions.loc[held.index] = model.predict(held[FEATURE_NAMES])

    report = {
        "schema_version": SCHEMA_VERSION,
        "model": "LogisticRegression",
        "n_features": len(FEATURE_NAMES),
        "sequences": int(len(table)),
        "participants": len(participants),
        "class_counts": {str(k): int(v) for k, v in table["label"].value_counts().sort_index().items()},
        "split": assignment,
        "split_class_balance": {
            name: {str(k): int(v) for k, v in part["label"].value_counts().sort_index().items()}
            for name, part in (("train", train), ("validation", validation), ("test", test))
        },
        "selection": selection,
        "chosen_C": chosen_c,
        "validation": metrics(validation["label"], final.predict(validation[FEATURE_NAMES])),
        "test": metrics(test["label"], test_predictions),
        "test_per_participant": per_participant(test, test_predictions),
        "lopo_all_participants": metrics(table["label"], lopo_predictions.to_numpy()),
    }

    if write:
        if (ARTIFACT_PATH.exists() or METADATA_PATH.exists()) and not force:
            raise SystemExit(f"refusing to overwrite {ARTIFACT_PATH.name}; pass --force")
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump(final, ARTIFACT_PATH)
        import hashlib
        digest = hashlib.sha256(ARTIFACT_PATH.read_bytes()).hexdigest()
        metadata = {
            "exercise": "pushup",
            "model_name": "Logistic Regression (MediaPipe common-13)",
            "task": "binary_classification",
            "classes": {"0": "incorrect", "1": "correct"},
            "schema_version": SCHEMA_VERSION,
            "input_schema": "mediapipe33_common13_xy_16frames",
            "source_training_schema": "rehab24_6_26joint_xy_16frames",
            "feature_columns": FEATURE_NAMES,
            "n_features": len(FEATURE_NAMES),
            "joint_mapping": {
                str(mp): {"mediapipe": name, "rehab_index": REHAB_INDEX_BY_MEDIAPIPE[mp]}
                for name, mp in COMMON_LANDMARKS
            },
            "dataset": {
                "path": "datasets/processed/pushup_processed.csv",
                "provenance": "Genuine labelled REHAB24-6 Push-up sequences; common joints only.",
                "participants": len(participants),
                "sequences": int(len(table)),
            },
            "training": {
                "script": "scripts/train_pushup_mp33.py",
                "seed": 42,
                "sklearn_version": sklearn.__version__,
                "split_policy": "participant-grouped; no frame-level splitting",
                "candidates": list(CANDIDATES),
                "chosen_C": chosen_c,
                "trained_at": datetime.now(timezone.utc).isoformat(),
            },
            "evaluation": report,
            "caveats": [
                "Coordinates are cross-domain: Motive training joints vs MediaPipe webcam inference.",
                "Probabilities are raw Logistic Regression outputs and are not calibrated.",
                "The original 26-joint REHAB24-6 model is unchanged and remains the authoritative Push-up model.",
                "Webcam accuracy is unvalidated until physical-device testing.",
            ],
            "artifact": str(ARTIFACT_PATH.relative_to(ML_ROOT)),
            "artifact_sha256": digest,
        }
        METADATA_PATH.write_text(json.dumps(metadata, indent=2))
        report["artifact"] = str(ARTIFACT_PATH)
        report["artifact_sha256"] = digest
        report["metadata"] = str(METADATA_PATH)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write the separate artifact and metadata")
    parser.add_argument("--force", action="store_true", help="allow overwriting the new artifact")
    args = parser.parse_args()
    report = run(write=args.write, force=args.force)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
