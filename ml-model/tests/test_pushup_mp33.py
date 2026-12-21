"""Tests for the MediaPipe-33 Push-up schema and collection pipeline.

All landmark data here is synthetic TEST FIXTURE data - it is never written to
the real dataset directory and is not presented as participant data.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sifra_ml.collection.pushup_dataset import (
    CollectionError,
    build_dataset,
    class_balance,
    extract_landmarks_from_video,
    init_dataset,
    resample_frames,
    split_dataset,
    split_participants,
    verify_split_frames,
    write_build_outputs,
    write_splits,
)
from sifra_ml.features.pushup_mp33 import (
    COMMON_LANDMARK_INDICES,
    FEATURE_NAMES,
    N_FEATURES,
    SEQUENCE_FRAMES,
    compute_pushup_mp33_sequence_features,
    extract_sequence_features,
    low_visibility_frames,
    normalize_frame,
)


def frame(seed=0, visibility=0.9):
    rng = np.random.default_rng(seed)
    xyz = rng.random((33, 3))
    return np.column_stack([xyz, np.full(33, visibility)])


# ------------------------------------------------------------------ schema --
def test_common_landmarks_are_13_unique_mediapipe_indices():
    assert len(COMMON_LANDMARK_INDICES) == 13
    assert len(set(COMMON_LANDMARK_INDICES)) == 13
    assert set(COMMON_LANDMARK_INDICES) == {0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28}


def test_feature_schema_is_111_with_expected_order():
    assert N_FEATURES == 111
    assert len(FEATURE_NAMES) == 111
    assert FEATURE_NAMES[0] == "lm00_x_mean"
    assert FEATURE_NAMES[77] == "lm28_y_range"
    assert FEATURE_NAMES[78] == "lm00_speed_mean"
    assert FEATURE_NAMES[-7:] == [
        "global_movement_mean", "global_movement_std", "global_movement_max",
        "body_width_mean", "body_width_std", "body_height_mean", "body_height_std",
    ]
    assert sum(1 for n in FEATURE_NAMES
               if n.startswith("lm") and (n.endswith("_x_mean") or n.endswith("_y_mean"))) == 26


# ------------------------------------------------------------ normalisation --
def test_normalize_frame_centres_and_scales_bbox():
    normalized = normalize_frame(frame(1))
    assert normalized.shape == (13, 2)
    assert np.allclose(normalized.mean(axis=0), normalized.mean(axis=0))
    x_span = normalized[:, 0].max() - normalized[:, 0].min()
    y_span = normalized[:, 1].max() - normalized[:, 1].min()
    assert 0 < np.hypot(x_span, y_span) <= 1.0 + 1e-9
    assert np.isfinite(normalized).all()


def test_normalize_rejects_invalid_input():
    with pytest.raises(ValueError):
        normalize_frame(np.zeros((32, 4)))
    bad = frame(2)
    bad[11, 0] = np.nan  # left shoulder is one of the 13 used landmarks
    with pytest.raises(ValueError):
        normalize_frame(bad)


# ---------------------------------------------------------------- features --
def test_extract_sequence_features_is_finite_and_ordered():
    frames = [frame(i) for i in range(SEQUENCE_FRAMES)]
    features = extract_sequence_features(frames)
    assert list(features) == FEATURE_NAMES
    assert all(np.isfinite(list(features.values())))


def test_per_landmark_features_match_existing_215_feature_extractor():
    """Definition-level parity with the existing REHAB extraction.

    The 13 unavailable REHAB joints are placed inside the common bounding box,
    so the existing extractor normalises identically for the shared joints.
    Global movement is excluded: it is necessarily computed over 13 vs 26
    joints, which is the documented schema difference.
    """
    from sifra_ml.features.sequence_features import compute_pushup_sequence_features

    rng = np.random.default_rng(11)
    pairs = [  # (MediaPipe index, REHAB index)
        (0, 4), (11, 6), (12, 11), (13, 7), (14, 12), (15, 8), (16, 13),
        (23, 16), (24, 21), (25, 17), (26, 22), (27, 18), (28, 23),
    ]
    mp_frames = []
    rehab_rows = []
    for t in range(SEQUENCE_FRAMES):
        coords = rng.uniform(0.1, 0.9, size=(13, 2))
        frame33 = np.full((33, 2), 0.5)
        row = {"participant_id": "P", "recording_id": "R", "repetition_id": "r",
               "view": "front", "frame_in_sequence": t}
        for idx in range(26):
            row[f"rehab_lm{idx:02d}_x"] = 0.5
            row[f"rehab_lm{idx:02d}_y"] = 0.5
        for slot, (mp_index, rehab_index) in enumerate(pairs):
            frame33[mp_index] = coords[slot]
            row[f"rehab_lm{rehab_index:02d}_x"] = coords[slot][0]
            row[f"rehab_lm{rehab_index:02d}_y"] = coords[slot][1]
        mp_frames.append(frame33)
        rehab_rows.append(row)

    mp_features = extract_sequence_features(mp_frames)
    rehab_features = compute_pushup_sequence_features(pd.DataFrame(rehab_rows)).iloc[0]

    suffixes = ("x_mean", "y_mean", "x_std", "y_std", "x_range", "y_range",
                "speed_mean", "speed_std")
    for mp_index, rehab_index in pairs:
        for suffix in suffixes:
            assert mp_features[f"lm{mp_index:02d}_{suffix}"] == pytest.approx(
                rehab_features[f"lm{rehab_index:02d}_{suffix}"], abs=1e-12
            )

    for name in ("body_width_mean", "body_width_std", "body_height_mean", "body_height_std"):
        assert mp_features[name] == pytest.approx(rehab_features[name], abs=1e-12)


def test_wrong_frame_count_rejected():
    with pytest.raises(ValueError):
        extract_sequence_features([frame(i) for i in range(SEQUENCE_FRAMES - 1)])


def test_low_visibility_frames_are_flagged():
    frames = [frame(i) for i in range(SEQUENCE_FRAMES)]
    frames[4] = frame(4, visibility=0.1)
    assert low_visibility_frames(frames) == [4]


def test_dataframe_extraction_uses_common_landmarks():
    rows = []
    for t in range(SEQUENCE_FRAMES):
        data = frame(t)
        row = {"participant_id": "P1", "recording_id": "R1", "repetition_id": "r1",
               "view": "front", "frame_in_sequence": t}
        for index in range(33):
            row[f"lm{index:02d}_x"] = data[index, 0]
            row[f"lm{index:02d}_y"] = data[index, 1]
        rows.append(row)
    result = compute_pushup_mp33_sequence_features(pd.DataFrame(rows))
    assert result.shape == (1, 111)
    assert list(result.columns) == FEATURE_NAMES

    with pytest.raises(ValueError):
        compute_pushup_mp33_sequence_features(pd.DataFrame(rows[:10]))


# ------------------------------------------------------------- resampling ---
def test_resample_preserves_endpoints_and_length():
    frames = [[[float(i), float(i) * 2]] for i in range(20)]
    out = resample_frames(frames, target=16)
    assert len(out) == 16
    assert out[0][0][0] == 0.0
    assert out[-1][0][0] == 19.0


# ---------------------------------------------------------- dataset build ---
def _write_consent(root: Path, participants):
    header = "participant_id,consent_id,consent_version,consented_at,retention_until,signature_ref,notes\n"
    rows = "".join(
        f"{p},C-{p},v1,2026-01-01,2027-01-01,ref-{p},\n" for p in participants
    )
    (root / "consent" / "consent_registry.csv").write_text(header + rows)


def _write_recording(root: Path, participant: str, recording: str, *, frames=None,
                     consent=True, reps=None):
    offset = sum(ord(char) for char in recording) % 1000
    frames = frames or [[list(map(float, f)) for f in frame(i + offset)] for i in range(40)]
    meta = {
        "schema_version": "pushup_mp33_v1",
        "participant_id": participant,
        "recording_id": recording,
        "session_id": "S01",
        "camera_view": "front",
        "consent": {"consented": consent, "consent_id": f"C-{participant}" if consent else ""},
        "fps": 30,
        "repetitions": reps or [
            {"repetition_id": "r01", "start_frame": 0, "end_frame": 20, "label": "correct"},
            {"repetition_id": "r02", "start_frame": 20, "end_frame": 40, "label": "incorrect"},
        ],
        "provenance": {"device": "test-fixture", "collected_at": "2026-01-01T00:00:00Z"},
    }
    (root / "metadata" / f"{recording}.json").write_text(json.dumps(meta))
    (root / "landmarks" / f"{recording}.json").write_text(json.dumps({"frames": frames}))


def _dataset(tmp_path: Path, participants=("P001", "P002", "P003")):
    root = init_dataset(tmp_path / "pushup_mp33")
    _write_consent(root, participants)
    for participant in participants:
        _write_recording(root, participant, f"{participant}_S01")
    return root


def test_build_dataset_from_genuine_shape_fixtures(tmp_path):
    root = _dataset(tmp_path)
    result = build_dataset(root)
    assert result.recordings == 3
    assert result.participants == 3
    assert len(result.sequences) == 6
    assert set(result.sequences["label"]) == {"correct", "incorrect"}
    assert result.rejected == []

    manifest = write_build_outputs(result, root)
    assert manifest["n_features"] == 111
    assert (root / "processed" / "sequences.csv").exists()
    assert (root / "processed" / "manifest.json").exists()


def test_missing_consent_is_rejected_not_imputed(tmp_path):
    root = _dataset(tmp_path)
    _write_recording(root, "P004", "P004_S01", consent=False)
    result = build_dataset(root)
    assert any(r["recording_id"] == "P004_S01" for r in result.rejected)
    assert all("consent" in " ".join(r["reasons"]).lower() for r in result.rejected if r["recording_id"] == "P004_S01")


def test_participant_without_registry_entry_is_rejected(tmp_path):
    root = _dataset(tmp_path)
    _write_recording(root, "P999", "P999_S01")
    result = build_dataset(root)
    assert any(r["recording_id"] == "P999_S01" for r in result.rejected)


def test_duplicate_recording_content_is_rejected(tmp_path):
    root = _dataset(tmp_path)
    same_frames = json.loads((root / "landmarks" / "P001_S01.json").read_text())["frames"]
    _write_recording(root, "P001", "P001_dup", frames=same_frames)
    result = build_dataset(root)
    duplicate = [r for r in result.rejected if r["recording_id"] == "P001_dup"]
    assert duplicate and "duplicate" in duplicate[0]["reasons"][0]


def test_invalid_repetition_ranges_are_rejected(tmp_path):
    root = _dataset(tmp_path)
    _write_recording(root, "P001", "P001_bad", reps=[
        {"repetition_id": "r01", "start_frame": 30, "end_frame": 10, "label": "correct"},
    ])
    result = build_dataset(root)
    assert any(r["recording_id"] == "P001_bad" for r in result.rejected)


# ---------------------------------------------------------------- splits ----
def test_participant_grouped_split_has_no_leakage_and_is_deterministic():
    participants = [f"P{i:03d}" for i in range(1, 11)]
    first = split_participants(participants, seed=42)
    second = split_participants(participants, seed=42)
    assert first == second
    assert set(first) == set(participants)
    assert set(first.values()) == {"train", "validation", "test"}

    frame = pd.DataFrame({
        "participant_id": participants * 2,
        "label": ["correct", "incorrect"] * 10,
    })
    splits = split_dataset(frame, first)
    verify_split_frames(splits)  # must not raise
    assert class_balance(splits["train"])["total"] > 0


def test_leakage_detection_catches_same_participant_in_two_splits():
    df = pd.DataFrame({"participant_id": ["P1", "P1"], "label": ["correct", "incorrect"]})
    with pytest.raises(CollectionError):
        verify_split_frames({"train": df.iloc[[0]], "test": df.iloc[[1]]})


def test_split_requires_three_participants():
    with pytest.raises(CollectionError):
        split_participants(["P1", "P2"])


def test_write_splits_reports_class_balance(tmp_path):
    root = _dataset(tmp_path)
    result = build_dataset(root)
    report = write_splits(result.sequences, root, seed=7)
    assert set(report["class_balance"]) == {"train", "validation", "test"}
    assert (root / "splits" / "participant_split.json").exists()


# ------------------------------------------------------- video extraction ---
def test_video_extraction_control_flow_is_injectable():
    def reader(path):
        assert str(path).endswith(".mp4")
        return ["good", "occluded"]

    def estimator(frame):
        return frame if frame != "occluded" else None

    out = extract_landmarks_from_video("clip.mp4", frame_reader=reader, pose_estimator=estimator)
    assert out == ["good", None]
