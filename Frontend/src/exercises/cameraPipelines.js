/**
 * Exercise-specific camera pipelines.
 *
 * Both exercises share the same MediaPipe Pose-33 browser extractor, but they
 * have different ML input contracts and therefore different capabilities:
 *
 *  - Squat: MediaPipe-33 -> 429 features -> existing XGBoost sequence model.
 *  - Push-up: the existing Push-up sequence model requires the REHAB24-6
 *    26-joint Motive skeleton, which a webcam/MediaPipe pipeline cannot
 *    produce without fabricating joints. Sequence ML therefore stays off and
 *    the UI says so; repetition tracking and rule-based coaching stay on.
 *
 * Only one pipeline is mounted at a time, so there is never a second webcam
 * stream.
 */

import { PUSHUP_ESTIMATOR_SCHEMA } from "./pushupPoseEstimator";

export const POSE_MODEL_MEDIAPIPE_33 = "mediapipe_pose_33";

const BASE_CAMERA = Object.freeze({
  facingMode: "user",
  width: 1280,
  height: 720,
});

export const CAMERA_PIPELINES = Object.freeze({
  squat: Object.freeze({
    exercise: "squat",
    label: "Squat",
    poseModel: POSE_MODEL_MEDIAPIPE_33,
    landmarks: 33,
    sequenceSchema: "mediapipe33_xy_16frames",
    sequenceMlEnabled: true,
    legacyAngleMlEnabled: true,
    mlUnavailableMessage: "",
    cameraConstraints: BASE_CAMERA,
  }),
  pushup: Object.freeze({
    exercise: "pushup",
    label: "Push-up",
    poseModel: POSE_MODEL_MEDIAPIPE_33,
    landmarks: 33,
    sequenceSchema: "mediapipe33_common13_xy_16frames",
    poseEstimatorSchema: PUSHUP_ESTIMATOR_SCHEMA,
    // The original REHAB24-6 estimator is still unavailable; the live ML path
    // is the separate MediaPipe common-13 model instead.
    poseEstimatorAvailable: false,
    sequenceMlEnabled: true,
    // The legacy angle model is not the 26-joint Push-up model. Showing its
    // Push-up labels as ML form verdicts would overstate what was measured.
    legacyAngleMlEnabled: false,
    mlUnavailableLabel: "ML: UNAVAILABLE",
    mlUnavailableMessage: "",
    mlDisclaimer:
      "Separate MediaPipe common-13 Push-up model trained from genuine Push-up labels. Cross-domain and uncalibrated; webcam quality is pending physical validation.",
    cameraConstraints: BASE_CAMERA,
  }),
});

/** Resolve the pipeline for an exercise name; unknown exercises get null. */
export function getCameraPipeline(exercise) {
  return CAMERA_PIPELINES[String(exercise || "").trim().toLowerCase()] || null;
}
