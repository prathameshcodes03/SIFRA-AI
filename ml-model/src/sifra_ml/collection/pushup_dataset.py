"""Genuine MediaPipe-33 Push-up dataset collection and preparation.

This pipeline never invents participants or data. It ingests real landmark
recordings with consent metadata, validates them, resamples annotated
repetitions to the fixed 16-frame window, extracts the 111 common-landmark
features, and produces participant-grouped splits.

Private raw videos and landmark exports are never committed; see
``datasets/pushup_mp33/README.md``.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator, Sequence

import numpy as np
import pandas as pd

from sifra_ml.features.pushup_mp33 import (
    COMMON_LANDMARK_INDICES,
    FEATURE_NAMES,
    MIN_VISIBILITY,
    N_FEATURES,
    SCHEMA_VERSION as FEATURE_SCHEMA_VERSION,
    SEQUENCE_FRAMES,
    extract_sequence_features,
    low_visibility_frames,
)

SCHEMA_VERSION = "pushup_mp33_v1"
LABELS = ("correct", "incorrect")
REQUIRED_METADATA_FIELDS = (
    "schema_version",
    "participant_id",
    "recording_id",
    "session_id",
    "camera_view",
    "consent",
    "fps",
    "repetitions",
    "provenance",
)
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CONSENT_REGISTRY_COLUMNS = (
    "participant_id",
    "consent_id",
    "consent_version",
    "consented_at",
    "retention_until",
    "signature_ref",
    "notes",
)


class CollectionError(RuntimeError):
    """Raised when a collection step cannot proceed honestly."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


# --------------------------------------------------------------------- init --
def init_dataset(root: str | Path) -> Path:
    """Create the private dataset layout without overwriting anything."""
    root = Path(root)
    for name in ("raw", "landmarks", "metadata", "processed", "splits", "rejected", "consent"):
        (root / name).mkdir(parents=True, exist_ok=True)
    registry = root / "consent" / "consent_registry.csv"
    if not registry.exists():
        registry.write_text(",".join(CONSENT_REGISTRY_COLUMNS) + "\n")
    return root


# ------------------------------------------------------------------ inputs ---
def load_landmarks(path: str | Path) -> list:
    """Load ``{"frames": [...]}`` or a bare list of frames."""
    data = json.loads(Path(path).read_text())
    frames = data.get("frames") if isinstance(data, dict) else data
    if not isinstance(frames, list) or not frames:
        raise CollectionError(f"{path}: no landmark frames found")
    return frames


def load_metadata(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text())
    if not isinstance(data, dict):
        raise CollectionError(f"{path}: metadata must be a JSON object")
    return data


# -------------------------------------------------------------- validation ---
def validate_frame(frame) -> list[str]:
    issues: list[str] = []
    try:
        array = np.asarray(frame, dtype=float)
    except (TypeError, ValueError):
        return ["frame is not numeric"]
    if array.ndim != 2 or array.shape[0] not in (33, len(COMMON_LANDMARK_INDICES)):
        issues.append(f"expected 33 MediaPipe landmarks, got shape {array.shape}")
        return issues
    if array.shape[1] < 2:
        issues.append("landmarks need at least x and y")
    if not np.isfinite(array[:, :2]).all():
        issues.append("non-finite landmark coordinates")
    return issues


def validate_recording(
    metadata: dict,
    frames: Sequence,
    *,
    min_visibility: float = MIN_VISIBILITY,
    max_low_visibility_frames: int = 2,
) -> list[str]:
    """Return human-readable issues; an empty list means the recording is usable."""
    issues: list[str] = []
    for field in REQUIRED_METADATA_FIELDS:
        if not metadata.get(field):
            issues.append(f"missing metadata field: {field}")

    if metadata.get("schema_version") not in (None, SCHEMA_VERSION):
        issues.append(f"unsupported schema_version: {metadata.get('schema_version')}")

    for field in ("participant_id", "recording_id", "session_id"):
        value = str(metadata.get(field) or "")
        if value and not ID_PATTERN.match(value):
            issues.append(f"invalid {field}")

    consent = metadata.get("consent") or {}
    if consent.get("consented") is not True:
        issues.append("participant consent is not recorded as granted")
    if not consent.get("consent_id"):
        issues.append("consent_id is missing")

    if not frames:
        issues.append("no frames")
        return issues

    for index, frame in enumerate(frames):
        frame_issues = validate_frame(frame)
        for issue in frame_issues:
            issues.append(f"frame {index}: {issue}")
        if len(issues) > 20:
            issues.append("too many frame issues; stopping early")
            return issues

    flagged = low_visibility_frames(list(frames), min_visibility=min_visibility)
    if len(flagged) > max_low_visibility_frames:
        issues.append(
            f"{len(flagged)} frames have a common landmark below visibility "
            f"{min_visibility} (max allowed {max_low_visibility_frames})"
        )

    repetitions = metadata.get("repetitions")
    if not isinstance(repetitions, list) or not repetitions:
        issues.append("no repetition annotations")
        return issues

    seen: set[str] = set()
    for rep in repetitions:
        rep_id = str(rep.get("repetition_id") or "")
        if not ID_PATTERN.match(rep_id):
            issues.append(f"invalid repetition_id: {rep_id!r}")
            continue
        if rep_id in seen:
            issues.append(f"duplicate repetition_id: {rep_id}")
        seen.add(rep_id)
        if rep.get("label") not in LABELS:
            issues.append(f"{rep_id}: label must be one of {LABELS}")
        try:
            start, end = int(rep["start_frame"]), int(rep["end_frame"])
        except (KeyError, TypeError, ValueError):
            issues.append(f"{rep_id}: start_frame/end_frame must be integers")
            continue
        if start < 0 or end > len(frames) or end - start < 2:
            issues.append(f"{rep_id}: invalid frame range [{start}, {end}) for {len(frames)} frames")
    return issues


# -------------------------------------------------------------- processing ---
def resample_frames(frames: Sequence, target: int = SEQUENCE_FRAMES) -> list:
    """Linearly resample a genuine repetition to the fixed model window."""
    if len(frames) < 2:
        raise CollectionError("cannot resample a repetition shorter than 2 frames")
    if len(frames) == target:
        return [list(frame) for frame in frames]
    array = np.asarray(frames, dtype=float)
    if array.ndim != 3:
        raise CollectionError("frames must be (time, landmarks, coordinates)")
    source = np.linspace(0, len(frames) - 1, len(frames))
    destination = np.linspace(0, len(frames) - 1, target)
    out = np.empty((target, array.shape[1], array.shape[2]), dtype=float)
    for landmark in range(array.shape[1]):
        for coordinate in range(array.shape[2]):
            out[:, landmark, coordinate] = np.interp(
                destination, source, array[:, landmark, coordinate]
            )
    return out.tolist()


def _canonical_hash(frames: Sequence) -> str:
    return sha256_bytes(json.dumps(frames, sort_keys=True).encode("utf-8"))


def _consent_registry(root: Path) -> dict[str, dict]:
    registry = root / "consent" / "consent_registry.csv"
    if not registry.exists():
        return {}
    with open(registry, newline="") as handle:
        return {row["participant_id"]: row for row in csv.DictReader(handle) if row.get("participant_id")}


@dataclass
class BuildResult:
    sequences: pd.DataFrame
    rejected: list[dict]
    recordings: int
    participants: int


def build_dataset(root: str | Path) -> BuildResult:
    """Validate all recordings and emit one 111-feature row per repetition."""
    root = Path(root)
    metadata_dir = root / "metadata"
    landmarks_dir = root / "landmarks"
    if not metadata_dir.exists() or not landmarks_dir.exists():
        raise CollectionError("dataset root needs metadata/ and landmarks/ directories")

    consent = _consent_registry(root)
    seen_hashes: dict[str, str] = {}
    rows: list[dict] = []
    rejected: list[dict] = []
    recordings = 0
    participants: set[str] = set()

    for meta_path in sorted(metadata_dir.glob("*.json")):
        metadata = load_metadata(meta_path)
        recording_id = str(metadata.get("recording_id") or meta_path.stem)
        landmarks_path = landmarks_dir / f"{recording_id}.json"
        if not landmarks_path.exists():
            rejected.append({"recording_id": recording_id, "reasons": ["landmarks file missing"]})
            continue
        try:
            frames = load_landmarks(landmarks_path)
        except (CollectionError, json.JSONDecodeError) as exc:
            rejected.append({"recording_id": recording_id, "reasons": [f"landmarks unreadable: {exc}"]})
            continue

        issues = validate_recording(metadata, frames)
        participant_id = str(metadata.get("participant_id") or "")
        if participant_id and consent and participant_id not in consent:
            issues.append("participant has no consent registry entry")
        if issues:
            rejected.append({"recording_id": recording_id, "reasons": issues})
            continue

        content_hash = _canonical_hash(frames)
        if content_hash in seen_hashes:
            rejected.append({
                "recording_id": recording_id,
                "reasons": [f"duplicate recording content (same as {seen_hashes[content_hash]})"],
            })
            continue
        seen_hashes[content_hash] = recording_id
        recordings += 1
        participants.add(participant_id)

        for rep in metadata["repetitions"]:
            rep_id = str(rep["repetition_id"])
            start, end = int(rep["start_frame"]), int(rep["end_frame"])
            label = str(rep["label"])
            try:
                window = resample_frames(frames[start:end])
                features = extract_sequence_features(window)
            except (CollectionError, ValueError) as exc:
                rejected.append({"recording_id": recording_id, "repetition_id": rep_id,
                                 "reasons": [f"feature extraction failed: {exc}"]})
                continue
            rows.append({
                "participant_id": participant_id,
                "recording_id": recording_id,
                "repetition_id": rep_id,
                "view": str(metadata.get("camera_view") or "unknown"),
                "label": label,
                "source_frames": end - start,
                "resampled": end - start != SEQUENCE_FRAMES,
                "recording_sha256": content_hash,
                "schema_version": FEATURE_SCHEMA_VERSION,
                **features,
            })

    sequences = pd.DataFrame(rows)
    if not sequences.empty:
        sequences = sequences[
            ["participant_id", "recording_id", "repetition_id", "view", "label",
             "source_frames", "resampled", "recording_sha256", "schema_version"]
            + FEATURE_NAMES
        ]
    return BuildResult(sequences=sequences, rejected=rejected,
                       recordings=recordings, participants=len(participants))


def write_build_outputs(result: BuildResult, root: str | Path) -> dict:
    root = Path(root)
    (root / "processed").mkdir(parents=True, exist_ok=True)
    (root / "rejected").mkdir(parents=True, exist_ok=True)
    sequences_path = root / "processed" / "sequences.csv"
    result.sequences.to_csv(sequences_path, index=False)

    rejected_path = root / "rejected" / "report.jsonl"
    with open(rejected_path, "w") as handle:
        for item in result.rejected:
            handle.write(json.dumps(item) + "\n")

    balance = {}
    if not result.sequences.empty:
        balance = result.sequences["label"].value_counts().to_dict()
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "feature_schema": FEATURE_SCHEMA_VERSION,
        "n_features": N_FEATURES,
        "created_at": _utc_now(),
        "recordings_accepted": result.recordings,
        "participants": result.participants,
        "sequences": int(len(result.sequences)),
        "rejected": len(result.rejected),
        "label_balance": balance,
    }
    (root / "processed" / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


# ------------------------------------------------------------------ splits ---
def split_participants(
    participants: Iterable[str],
    *,
    ratios: tuple[float, float, float] = (0.6, 0.2, 0.2),
    seed: int = 42,
) -> dict[str, str]:
    """Deterministic participant-grouped train/validation/test assignment."""
    unique = sorted({str(p) for p in participants})
    if len(unique) < 3:
        raise CollectionError("at least 3 participants are required for train/validation/test")
    if any(r <= 0 for r in ratios) or abs(sum(ratios) - 1.0) > 1e-6:
        raise CollectionError("ratios must be positive and sum to 1")

    shuffled = unique[:]
    random.Random(seed).shuffle(shuffled)
    n = len(shuffled)
    n_train = max(1, int(round(n * ratios[0])))
    n_val = max(1, int(round(n * ratios[1])))
    if n_train + n_val >= n:
        n_train = max(1, n - 2)
        n_val = 1
    assignment = {}
    for index, participant in enumerate(shuffled):
        if index < n_train:
            assignment[participant] = "train"
        elif index < n_train + n_val:
            assignment[participant] = "validation"
        else:
            assignment[participant] = "test"
    verify_no_participant_leakage(assignment)
    return assignment


def verify_no_participant_leakage(assignment: dict[str, str]) -> None:
    if len(set(assignment.values()) - {"train", "validation", "test"}):
        raise CollectionError("unknown split name")


def verify_split_frames(splits: dict[str, pd.DataFrame]) -> None:
    """A participant must appear in exactly one split (no leakage)."""
    seen: dict[str, str] = {}
    for name, frame in splits.items():
        if frame.empty:
            continue
        for participant in set(frame["participant_id"].astype(str)):
            if participant in seen and seen[participant] != name:
                raise CollectionError(
                    f"participant {participant} leaks across {seen[participant]} and {name}"
                )
            seen[participant] = name


def class_balance(frame: pd.DataFrame) -> dict:
    if frame.empty:
        return {"total": 0, "by_label": {}, "ratios": {}}
    counts = frame["label"].value_counts().to_dict()
    total = int(len(frame))
    return {
        "total": total,
        "by_label": {k: int(v) for k, v in counts.items()},
        "ratios": {k: round(v / total, 4) for k, v in counts.items()},
    }


def split_dataset(sequences: pd.DataFrame, assignment: dict[str, str]) -> dict[str, pd.DataFrame]:
    unknown = set(sequences["participant_id"].astype(str)) - set(assignment)
    if unknown:
        raise CollectionError(f"participants missing from split: {sorted(unknown)[:3]}")
    frame = sequences.copy()
    frame["split"] = frame["participant_id"].astype(str).map(assignment)
    return {name: frame[frame["split"] == name].copy()
            for name in ("train", "validation", "test")}


def write_splits(sequences: pd.DataFrame, root: str | Path, *,
                 ratios: tuple[float, float, float] = (0.6, 0.2, 0.2),
                 seed: int = 42) -> dict:
    root = Path(root)
    (root / "splits").mkdir(parents=True, exist_ok=True)
    assignment = split_participants(sequences["participant_id"], ratios=ratios, seed=seed)
    splits = split_dataset(sequences, assignment)
    verify_split_frames(splits)
    report = {
        "seed": seed,
        "ratios": list(ratios),
        "participants": assignment,
        "class_balance": {name: class_balance(frame) for name, frame in splits.items()},
    }
    (root / "splits" / "participant_split.json").write_text(json.dumps(report, indent=2))
    for name, frame in splits.items():
        frame.to_csv(root / "splits" / f"{name}.csv", index=False)
    return report


# ------------------------------------------------------- optional extraction --
def _opencv_frames(video_path: Path) -> Iterator:
    try:
        import cv2  # type: ignore
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise CollectionError(
            "video extraction needs opencv-python and mediapipe in a Python 3.11 "
            "environment: pip install opencv-python mediapipe"
        ) from exc
    capture = cv2.VideoCapture(str(video_path))
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            yield cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    finally:
        capture.release()


def _mediapipe_pose_estimator():  # pragma: no cover - optional dependency
    try:
        import mediapipe as mp  # type: ignore
    except ImportError as exc:
        raise CollectionError(
            "video extraction needs mediapipe in a Python 3.11 environment"
        ) from exc
    pose = mp.solutions.pose.Pose(static_image_mode=False, model_complexity=1)

    def estimate(rgb_frame):
        result = pose.process(rgb_frame)
        if not result.pose_landmarks:
            return None
        return [[lm.x, lm.y, lm.z, lm.visibility] for lm in result.pose_landmarks.landmark]

    return estimate


def extract_landmarks_from_video(
    video_path: str | Path,
    *,
    frame_reader: Callable[[Path], Iterable] | None = None,
    pose_estimator: Callable[[object], list | None] | None = None,
) -> list:
    """Extract MediaPipe-33 landmarks from a video.

    Dependencies are injectable so the control flow is testable without
    OpenCV/MediaPipe installed. Frames with no detected pose are preserved as
    ``None`` so downstream validation can reject them instead of silently
    shifting the timeline.
    """
    path = Path(video_path)
    reader = frame_reader or _opencv_frames
    estimator = pose_estimator or _mediapipe_pose_estimator()
    return [estimator(frame) for frame in reader(path)]
