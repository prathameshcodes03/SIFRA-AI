# SIFRA Push-up MediaPipe-33 dataset

Private collection area for a **separate** Push-up model that can run on the
live SIFRA camera. The existing REHAB24-6 215-feature model is untouched.

## Schema

- Source: MediaPipe Pose, 33 landmarks per frame.
- Used landmarks: the 13 genuine common landmarks with REHAB24-6:
  `nose(0)`, `left_shoulder(11)`, `right_shoulder(12)`, `left_elbow(13)`,
  `right_elbow(14)`, `left_wrist(15)`, `right_wrist(16)`, `left_hip(23)`,
  `right_hip(24)`, `left_knee(25)`, `right_knee(26)`, `left_ankle(27)`,
  `right_ankle(28)`.
- Per-frame normalisation: bounding-box centre and diagonal of those 13
  landmarks (x/y only).
- Sequence length: exactly 16 frames per repetition (longer annotated
  repetitions are linearly resampled; the original length is recorded).
- Features: 111 = 13 x 8 (`x/y_mean`, `x/y_std`, `x/y_range`,
  `speed_mean`, `speed_std`) + 7 global/body features.
- Visibility: stored per landmark; a repetition is rejected when more than 2
  frames contain a common landmark below visibility 0.5.
- Missing landmarks / non-finite coordinates: the recording is rejected, never
  imputed.

## Privacy and consent

- Obtain written/recorded consent before any recording.
- Participants are referenced by pseudonymous IDs only; no names or contact
  details in this folder or in metadata.
- Raw videos and landmark exports are **gitignored** and must never be pushed.
- Recommended retention: keep raw video only while it is needed for landmark
  extraction (e.g. 30 days), then delete; keep derived landmark/feature files
  for the agreed research period. Record `retention_until` in the consent
  registry.
- A participant can request deletion; remove their raw files, landmarks,
  metadata and every derived row.

## Workflow

1. `python scripts/pushup_dataset.py init`
2. Record Push-up sets (correct and incorrect repetitions), one file per set,
   with a stable camera view and participant ID.
3. Extract MediaPipe-33 landmarks to `landmarks/<recording_id>.json`:
   `{"frames": [[[x, y, z, visibility] x 33], ...]}`.
4. Annotate repetitions in `metadata/<recording_id>.json`:
   ```json
   {
     "schema_version": "pushup_mp33_v1",
     "participant_id": "P001",
     "recording_id": "P001_S01_front",
     "session_id": "S01",
     "camera_view": "front",
     "consent": {"consented": true, "consent_id": "C-001"},
     "fps": 30,
     "repetitions": [
       {"repetition_id": "r01", "start_frame": 10, "end_frame": 42, "label": "correct"}
     ],
     "provenance": {"device": "phone", "collected_at": "2026-01-01T10:00:00Z"}
   }
   ```
5. Add the participant to `consent/consent_registry.csv` (template:
   `consent_registry.template.csv`).
6. `python scripts/pushup_dataset.py validate`
7. `python scripts/pushup_dataset.py build`
8. `python scripts/pushup_dataset.py split --seed 42`

Rejected recordings are written to `rejected/report.jsonl` with reasons; they
are never silently dropped or relabelled.

## Minimum coverage (recommended)

At least **10 participants** (matching the REHAB24-6 participant count) and
ideally 15-20, with at least 6 repetitions per class per participant, both
camera views where possible. Fewer participants make participant-grouped
validation unstable and risk participant-specific overfitting.

## Status

Collection pipeline only. No model has been trained and live Push-up ML is
still unavailable until an approved model exists.
