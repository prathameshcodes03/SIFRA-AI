"""MediaPipe-33 Push-up feature schema using only genuinely shared landmarks.

The existing 215-feature Push-up model expects the REHAB24-6 26-joint Motive
skeleton. MediaPipe Pose cannot produce 13 of those joints (Spine, Hips, hands,
toes...), so this module defines a separate, honest schema built from the 13
landmarks both skeletons can observe.

Feature *definitions* mirror the existing extraction exactly: for every
landmark, x/y mean, std and range; then speed mean/std; then global movement
and body bounding-box statistics. Coordinates are normalised per frame by the
bounding-box centre and diagonal of the 13 common landmarks. Because that
normalisation domain is necessarily smaller than the original 26-joint one,
values are NOT interchangeable with the 215-feature model.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

SCHEMA_VERSION = "mediapipe33_common13_xy_v1"
SEQUENCE_FRAMES = 16
MIN_VISIBILITY = 0.5

# (MediaPipe landmark name, MediaPipe Pose index). This is the conservative
# intersection with REHAB24-6: only unambiguous joints are used.
COMMON_LANDMARKS: tuple[tuple[str, int], ...] = (
    ("nose", 0),
    ("left_shoulder", 11),
    ("right_shoulder", 12),
    ("left_elbow", 13),
    ("right_elbow", 14),
    ("left_wrist", 15),
    ("right_wrist", 16),
    ("left_hip", 23),
    ("right_hip", 24),
    ("left_knee", 25),
    ("right_knee", 26),
    ("left_ankle", 27),
    ("right_ankle", 28),
)
COMMON_LANDMARK_INDICES: tuple[int, ...] = tuple(index for _, index in COMMON_LANDMARKS)
N_COMMON_LANDMARKS = len(COMMON_LANDMARKS)
SEQUENCE_COLUMNS = ["participant_id", "recording_id", "repetition_id", "view"]


def feature_names() -> list[str]:
    """The 111 features in extraction order (78 spatial, 26 speed, 7 global)."""
    names: list[str] = []
    for _, index in COMMON_LANDMARKS:
        for stat in ("mean", "std", "range"):
            names.extend([f"lm{index:02d}_x_{stat}", f"lm{index:02d}_y_{stat}"])
    for _, index in COMMON_LANDMARKS:
        names.extend([f"lm{index:02d}_speed_mean", f"lm{index:02d}_speed_std"])
    names.extend([
        "global_movement_mean",
        "global_movement_std",
        "global_movement_max",
        "body_width_mean",
        "body_width_std",
        "body_height_mean",
        "body_height_std",
    ])
    return names


FEATURE_NAMES = feature_names()
N_FEATURES = len(FEATURE_NAMES)


def _common_coordinates(frame: np.ndarray) -> np.ndarray:
    array = np.asarray(frame, dtype=float)
    if array.ndim != 2 or array.shape[1] < 2:
        raise ValueError("each frame must be (landmarks, >=2)")
    if array.shape[0] == 33:
        array = array[list(COMMON_LANDMARK_INDICES), :2]
    elif array.shape[0] == N_COMMON_LANDMARKS:
        array = array[:, :2]
    else:
        raise ValueError(
            f"expected 33 MediaPipe landmarks or the {N_COMMON_LANDMARKS} common ones, "
            f"got {array.shape[0]}"
        )
    if not np.isfinite(array).all():
        raise ValueError("landmark coordinates must be finite")
    return array


def normalize_frame(frame: np.ndarray) -> np.ndarray:
    """Centre and scale one frame by the common-landmark bounding box."""
    coords = _common_coordinates(frame)
    x_min, y_min = coords.min(axis=0)
    x_max, y_max = coords.max(axis=0)
    centre = np.array([(x_min + x_max) / 2, (y_min + y_max) / 2])
    diagonal = float(np.linalg.norm([x_max - x_min, y_max - y_min]))
    if diagonal < 1e-8:
        diagonal = 1.0
    return (coords - centre) / diagonal


def low_visibility_frames(
    frames: list[np.ndarray], *, min_visibility: float = MIN_VISIBILITY
) -> list[int]:
    """Frame indices where a common landmark is below the visibility floor.

    Frames with no visibility column are treated as visible (the browser
    extractor decides whether to export visibility; absence is not evidence
    of occlusion).
    """
    flagged: list[int] = []
    for index, frame in enumerate(frames):
        array = np.asarray(frame, dtype=float)
        if array.ndim != 2 or array.shape[1] < 4:
            continue
        visibility = array[list(COMMON_LANDMARK_INDICES), 3]
        if np.any(visibility < min_visibility):
            flagged.append(index)
    return flagged


def extract_sequence_features(frames: list[np.ndarray]) -> dict[str, float]:
    """Compute the 111 features for one repetition (exactly 16 frames)."""
    if len(frames) != SEQUENCE_FRAMES:
        raise ValueError(f"exactly {SEQUENCE_FRAMES} frames are required, got {len(frames)}")

    normalized = np.array([normalize_frame(frame) for frame in frames])
    features: dict[str, float] = {}

    for idx, (_, landmark_index) in enumerate(COMMON_LANDMARKS):
        x_values = normalized[:, idx, 0]
        y_values = normalized[:, idx, 1]
        features[f"lm{landmark_index:02d}_x_mean"] = float(np.mean(x_values))
        features[f"lm{landmark_index:02d}_y_mean"] = float(np.mean(y_values))
        features[f"lm{landmark_index:02d}_x_std"] = float(np.std(x_values))
        features[f"lm{landmark_index:02d}_y_std"] = float(np.std(y_values))
        features[f"lm{landmark_index:02d}_x_range"] = float(np.max(x_values) - np.min(x_values))
        features[f"lm{landmark_index:02d}_y_range"] = float(np.max(y_values) - np.min(y_values))

    speeds = np.linalg.norm(np.diff(normalized, axis=0), axis=2)
    for idx, (_, landmark_index) in enumerate(COMMON_LANDMARKS):
        speed = speeds[:, idx]
        features[f"lm{landmark_index:02d}_speed_mean"] = float(np.mean(speed))
        features[f"lm{landmark_index:02d}_speed_std"] = float(np.std(speed))

    centres = normalized.mean(axis=1)
    movement = np.linalg.norm(np.diff(centres, axis=0), axis=1)
    features["global_movement_mean"] = float(np.mean(movement))
    features["global_movement_std"] = float(np.std(movement))
    features["global_movement_max"] = float(np.max(movement))

    widths = [frame[:, 0].max() - frame[:, 0].min() for frame in normalized]
    heights = [frame[:, 1].max() - frame[:, 1].min() for frame in normalized]
    features["body_width_mean"] = float(np.mean(widths))
    features["body_width_std"] = float(np.std(widths))
    features["body_height_mean"] = float(np.mean(heights))
    features["body_height_std"] = float(np.std(heights))

    return {name: features[name] for name in FEATURE_NAMES}


def _coordinate_columns(columns) -> list[str]:
    present = set(columns)
    common = [f"lm{index:02d}" for index in COMMON_LANDMARK_INDICES]
    if all(f"{prefix}_{axis}" in present for prefix in common for axis in ("x", "y")):
        return common
    all_landmarks = [f"lm{index:02d}" for index in range(33)]
    if all(f"{prefix}_{axis}" in present for prefix in all_landmarks for axis in ("x", "y")):
        return common
    missing = [f"{p}_{a}" for p in common for a in ("x", "y") if f"{p}_{a}" not in present]
    raise ValueError(f"missing MediaPipe landmark columns: {missing[:3]}")


def _sequence_columns(df: pd.DataFrame) -> list[str]:
    columns = [c for c in SEQUENCE_COLUMNS if c in df.columns]
    if not columns:
        raise ValueError("frames need at least one sequence column")
    return columns


def compute_pushup_mp33_sequence_features(frames: pd.DataFrame) -> pd.DataFrame:
    """Feature table for MediaPipe-33 sequences, grouped per repetition.

    Accepts either all 33 landmark x/y columns or just the 13 common ones.
    Each group must contain exactly 16 frames; rejected groups raise with the
    sequence key so callers can quarantine the recording.
    """
    if not isinstance(frames, pd.DataFrame) or frames.empty:
        raise ValueError("frames must be a non-empty DataFrame")

    sequence_columns = _sequence_columns(frames)
    coordinate_prefixes = _coordinate_columns(frames.columns)
    if "frame_in_sequence" not in frames.columns:
        frames = frames.copy()
        frames["frame_in_sequence"] = frames.groupby(sequence_columns, sort=False).cumcount()

    records: list[dict] = []
    index: list[tuple] = []
    for key, group in frames.groupby(sequence_columns, sort=False, dropna=False):
        ordered = group.sort_values("frame_in_sequence")
        if len(ordered) != SEQUENCE_FRAMES:
            raise ValueError(f"sequence {key} has {len(ordered)} frames, expected {SEQUENCE_FRAMES}")
        frame_arrays = []
        for _, row in ordered.iterrows():
            frame_arrays.append([[float(row[f"{prefix}_x"]), float(row[f"{prefix}_y"])]
                                 for prefix in coordinate_prefixes])
        try:
            records.append(extract_sequence_features(frame_arrays))
        except ValueError as exc:
            raise ValueError(f"sequence {key}: {exc}") from exc
        index.append(key if isinstance(key, tuple) else (key,))

    result = pd.DataFrame(records, index=pd.MultiIndex.from_tuples(index, names=sequence_columns))
    return result[FEATURE_NAMES]
