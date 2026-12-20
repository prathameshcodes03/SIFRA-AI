"""SIFRA sequence feature extraction.

Reconstructed from the original training notebooks because the ``src`` tree
was deleted. The exported feature tables in ``datasets/processed`` are the
ground truth: ``tests/test_sequence_models.py`` asserts exact feature parity
for both exercises.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

SEQUENCE_COLUMNS = ["participant_id", "recording_id", "repetition_id", "view"]

SQUAT_ANGLE_COLUMNS = [
    "left_knee_angle",
    "right_knee_angle",
    "left_hip_angle",
    "right_hip_angle",
    "left_torso_inclination",
    "right_torso_inclination",
    "knee_angle_difference",
    "hip_angle_difference",
    "torso_inclination_difference",
]

PUSHUP_LANDMARKS = 26
SQUAT_LANDMARKS = 33


def _sequence_columns(df: pd.DataFrame) -> list[str]:
    columns = [c for c in SEQUENCE_COLUMNS if c in df.columns]
    if not columns:
        raise ValueError("frames need at least one sequence column")
    return columns


def _require_finite(df: pd.DataFrame, columns: list[str]) -> None:
    values = df[columns].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("landmark coordinates must be finite numbers")


def _calculate_angle(a, b, c):
    a, b, c = np.asarray(a, dtype=float), np.asarray(b, dtype=float), np.asarray(c, dtype=float)
    ba, bc = a - b, c - b
    denominator = np.maximum(
        np.linalg.norm(ba, axis=1) * np.linalg.norm(bc, axis=1), 1e-8
    )
    cosine = np.clip(np.sum(ba * bc, axis=1) / denominator, -1.0, 1.0)
    return np.degrees(np.arccos(cosine))


def _with_squat_angles(df: pd.DataFrame) -> pd.DataFrame:
    if all(c in df.columns for c in SQUAT_ANGLE_COLUMNS):
        return df
    required = [f"lm{i:02d}_{axis}" for i in range(SQUAT_LANDMARKS) for axis in ("x", "y")]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"missing squat landmark columns: {missing[:3]}")

    out = df.copy()
    left_knee = _calculate_angle(out[["lm23_x", "lm23_y"]].to_numpy(),
                                out[["lm25_x", "lm25_y"]].to_numpy(),
                                out[["lm27_x", "lm27_y"]].to_numpy())
    right_knee = _calculate_angle(out[["lm24_x", "lm24_y"]].to_numpy(),
                                 out[["lm26_x", "lm26_y"]].to_numpy(),
                                 out[["lm28_x", "lm28_y"]].to_numpy())
    left_hip = _calculate_angle(out[["lm11_x", "lm11_y"]].to_numpy(),
                               out[["lm23_x", "lm23_y"]].to_numpy(),
                               out[["lm25_x", "lm25_y"]].to_numpy())
    right_hip = _calculate_angle(out[["lm12_x", "lm12_y"]].to_numpy(),
                                out[["lm24_x", "lm24_y"]].to_numpy(),
                                out[["lm26_x", "lm26_y"]].to_numpy())

    left_dx = (out["lm11_x"] - out["lm23_x"]).abs()
    left_dy = (out["lm11_y"] - out["lm23_y"]).abs()
    right_dx = (out["lm12_x"] - out["lm24_x"]).abs()
    right_dy = (out["lm12_y"] - out["lm24_y"]).abs()
    left_torso = np.degrees(np.arctan2(left_dx, left_dy + 1e-8))
    right_torso = np.degrees(np.arctan2(right_dx, right_dy + 1e-8))

    out["left_knee_angle"] = left_knee
    out["right_knee_angle"] = right_knee
    out["left_hip_angle"] = left_hip
    out["right_hip_angle"] = right_hip
    out["left_torso_inclination"] = left_torso
    out["right_torso_inclination"] = right_torso
    out["knee_angle_difference"] = np.abs(left_knee - right_knee)
    out["hip_angle_difference"] = np.abs(left_hip - right_hip)
    out["torso_inclination_difference"] = np.abs(left_torso - right_torso)
    return out


def compute_squat_sequence_features(frames: pd.DataFrame) -> pd.DataFrame:
    """429 sequence features from 16-frame MediaPipe-33 sequences."""
    if not isinstance(frames, pd.DataFrame) or frames.empty:
        raise ValueError("frames must be a non-empty DataFrame")

    sequence_columns = _sequence_columns(frames)
    df = _with_squat_angles(frames)
    landmark_columns = [
        c for c in df.columns if c.startswith("lm") and c.endswith(("_x", "_y"))
    ]
    _require_finite(df, landmark_columns)

    if "frame_in_sequence" not in df.columns:
        df = df.copy()
        df["frame_in_sequence"] = df.groupby(sequence_columns, sort=False).cumcount()

    ordered = df.sort_values(sequence_columns + ["frame_in_sequence"]).copy()

    angle_changes = ordered.groupby(sequence_columns, sort=False, dropna=False)[
        SQUAT_ANGLE_COLUMNS
    ].diff()
    angle_changes.columns = [f"{c}_frame_change" for c in SQUAT_ANGLE_COLUMNS]
    ordered = pd.concat([ordered, angle_changes], axis=1)
    change_columns = angle_changes.columns.tolist()

    frame_features = landmark_columns + SQUAT_ANGLE_COLUMNS
    grouped = ordered.groupby(sequence_columns, sort=False, dropna=False)

    summary = grouped[frame_features].agg(["mean", "std", "min", "max"])
    summary.columns = [f"{feature}_{stat}" for feature, stat in summary.columns]

    ranges = grouped[frame_features].max() - grouped[frame_features].min()
    ranges.columns = [f"{column}_range" for column in ranges.columns]

    start = grouped[SQUAT_ANGLE_COLUMNS].first()
    start.columns = [f"{c}_start" for c in SQUAT_ANGLE_COLUMNS]
    end = grouped[SQUAT_ANGLE_COLUMNS].last()
    end.columns = [f"{c}_end" for c in SQUAT_ANGLE_COLUMNS]
    delta = grouped[SQUAT_ANGLE_COLUMNS].last() - grouped[SQUAT_ANGLE_COLUMNS].first()
    delta.columns = [f"{c}_delta" for c in SQUAT_ANGLE_COLUMNS]

    temporal = ordered.groupby(sequence_columns, sort=False, dropna=False)[
        change_columns
    ].agg(["mean", "std", "max"])
    temporal.columns = [f"{feature}_{stat}" for feature, stat in temporal.columns]

    return pd.concat([summary, ranges, start, end, delta, temporal], axis=1)


def _normalize_frame_coordinates(frame: pd.Series, landmark_ids: list[int]) -> np.ndarray:
    coords = np.array(
        [[frame[f"rehab_lm{lm:02d}_x"], frame[f"rehab_lm{lm:02d}_y"]] for lm in landmark_ids],
        dtype=float,
    )
    x_min, y_min = coords.min(axis=0)
    x_max, y_max = coords.max(axis=0)
    center = np.array([(x_min + x_max) / 2, (y_min + y_max) / 2])
    diagonal = np.linalg.norm([x_max - x_min, y_max - y_min])
    if not np.isfinite(diagonal):
        raise ValueError("landmark coordinates must be finite numbers")
    if diagonal < 1e-8:
        diagonal = 1.0
    return (coords - center) / diagonal


def _extract_pushup_sequence(sequence_df: pd.DataFrame, landmark_ids: list[int]) -> dict:
    sequence_df = sequence_df.sort_values("frame_in_sequence").reset_index(drop=True)
    normalized_frames = np.array(
        [_normalize_frame_coordinates(row, landmark_ids) for _, row in sequence_df.iterrows()]
    )
    features: dict[str, float] = {}

    for idx, landmark_id in enumerate(landmark_ids):
        x_values = normalized_frames[:, idx, 0]
        y_values = normalized_frames[:, idx, 1]
        features[f"lm{landmark_id:02d}_x_mean"] = np.mean(x_values)
        features[f"lm{landmark_id:02d}_y_mean"] = np.mean(y_values)
        features[f"lm{landmark_id:02d}_x_std"] = np.std(x_values)
        features[f"lm{landmark_id:02d}_y_std"] = np.std(y_values)
        features[f"lm{landmark_id:02d}_x_range"] = np.max(x_values) - np.min(x_values)
        features[f"lm{landmark_id:02d}_y_range"] = np.max(y_values) - np.min(y_values)

    frame_differences = np.diff(normalized_frames, axis=0)
    landmark_speeds = np.linalg.norm(frame_differences, axis=2)
    for idx, landmark_id in enumerate(landmark_ids):
        speed = landmark_speeds[:, idx]
        features[f"lm{landmark_id:02d}_speed_mean"] = np.mean(speed)
        features[f"lm{landmark_id:02d}_speed_std"] = np.std(speed)

    frame_centers = normalized_frames.mean(axis=1)
    center_movement = np.linalg.norm(np.diff(frame_centers, axis=0), axis=1)
    features["global_movement_mean"] = np.mean(center_movement)
    features["global_movement_std"] = np.std(center_movement)
    features["global_movement_max"] = np.max(center_movement)

    frame_widths = [frame[:, 0].max() - frame[:, 0].min() for frame in normalized_frames]
    frame_heights = [frame[:, 1].max() - frame[:, 1].min() for frame in normalized_frames]
    features["body_width_mean"] = np.mean(frame_widths)
    features["body_width_std"] = np.std(frame_widths)
    features["body_height_mean"] = np.mean(frame_heights)
    features["body_height_std"] = np.std(frame_heights)
    return features


def compute_pushup_sequence_features(frames: pd.DataFrame) -> pd.DataFrame:
    """215 sequence features from 16-frame REHAB24-6 26-joint sequences."""
    if not isinstance(frames, pd.DataFrame) or frames.empty:
        raise ValueError("frames must be a non-empty DataFrame")

    coordinate_columns = [c for c in frames.columns if re.fullmatch(r"rehab_lm\d+_[xy]", c)]
    landmark_ids = sorted({int(re.search(r"rehab_lm(\d+)", c).group(1)) for c in coordinate_columns})
    if len(landmark_ids) != PUSHUP_LANDMARKS or len(coordinate_columns) != 2 * PUSHUP_LANDMARKS:
        raise ValueError(
            f"push-up features require the REHAB24-6 {PUSHUP_LANDMARKS}-joint x/y schema"
        )
    _require_finite(frames, coordinate_columns)

    sequence_columns = _sequence_columns(frames)
    if "frame_in_sequence" not in frames.columns:
        frames = frames.copy()
        frames["frame_in_sequence"] = frames.groupby(sequence_columns, sort=False).cumcount()

    records = []
    for _, sequence_df in frames.groupby(sequence_columns, sort=False, dropna=False):
        records.append(_extract_pushup_sequence(sequence_df, landmark_ids))
    return pd.DataFrame(records, index=frames.groupby(
        sequence_columns, sort=False, dropna=False
    ).size().index)
