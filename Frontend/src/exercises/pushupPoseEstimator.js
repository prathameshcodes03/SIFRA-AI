/**
 * Dedicated Push-up pose-estimator boundary.
 *
 * The existing Push-up classifier requires the REHAB24-6 26-joint Motive
 * skeleton. MediaPipe Pose-33 is NOT a valid source for that schema: 13 of the
 * 26 joints (Spine, Hips, hands, toes...) have no genuine MediaPipe equivalent.
 *
 * This module defines the contract a real 26-joint estimator must satisfy and
 * refuses everything else. No estimator is registered because none has been
 * validated; callers must show the unavailable state rather than fabricate
 * joints or silently fall back to MediaPipe.
 */

export const REHAB24_6_JOINTS = Object.freeze([
  "Hips",
  "Spine",
  "Spine1",
  "Neck",
  "Head",
  "Head_end",
  "LeftShoulder",
  "LeftArm",
  "LeftForeArm",
  "LeftHand",
  "LeftHand_end",
  "RightShoulder",
  "RightArm",
  "RightForeArm",
  "RightHand",
  "RightHand_end",
  "LeftUpLeg",
  "LeftLeg",
  "LeftFoot",
  "LeftToeBase",
  "LeftToeBase_end",
  "RightUpLeg",
  "RightLeg",
  "RightFoot",
  "RightToeBase",
  "RightToeBase_end",
]);

export const REHAB24_6_LANDMARKS = REHAB24_6_JOINTS.length;
export const PUSHUP_ESTIMATOR_SCHEMA = "rehab24_6_26joint_xy";

export const PUSHUP_ESTIMATOR_UNAVAILABLE = Object.freeze({
  code: "no_validated_rehab24_6_estimator",
  message:
    "Push-up ML needs a validated REHAB24-6 26-joint estimator. MediaPipe-33 cannot provide it.",
});

/**
 * Validate one REHAB24-6 frame.
 * Accepted: 26 entries of [x, y] or [x, y, confidence].
 * Rejected: MediaPipe-33-shaped frames, missing/non-finite joints, bad confidence.
 */
export function validateRehab26Frame(frame, { minConfidence = 0 } = {}) {
  if (!Array.isArray(frame)) {
    return { ok: false, error: "frame must be an array of 26 joints" };
  }
  if (frame.length === 33) {
    return {
      ok: false,
      error: "MediaPipe-33 is not a REHAB24-6 source; refusing to fabricate 13 missing joints",
    };
  }
  if (frame.length !== REHAB24_6_LANDMARKS) {
    return { ok: false, error: `expected ${REHAB24_6_LANDMARKS} joints, got ${frame.length}` };
  }
  for (let index = 0; index < frame.length; index += 1) {
    const joint = frame[index];
    if (!Array.isArray(joint) || joint.length < 2) {
      return { ok: false, error: `joint ${index} needs at least x and y` };
    }
    const [x, y, confidence] = joint;
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      return { ok: false, error: `joint ${index} has a non-finite coordinate` };
    }
    if (confidence !== undefined) {
      if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
        return { ok: false, error: `joint ${index} has an invalid confidence` };
      }
      if (confidence < minConfidence) {
        return {
          ok: false,
          error: `joint ${index} confidence ${confidence} is below ${minConfidence}`,
        };
      }
    }
  }
  return { ok: true };
}

/**
 * Build an estimator from a provider.
 *
 * A provider is a function (input) => 26-joint frame. Without one, the
 * estimator is explicitly unavailable - it never falls back to MediaPipe.
 */
export function createPushupPoseEstimator(provider = null) {
  if (typeof provider !== "function") {
    return {
      available: false,
      schema: PUSHUP_ESTIMATOR_SCHEMA,
      reason: PUSHUP_ESTIMATOR_UNAVAILABLE,
      estimate: () => null,
    };
  }

  return {
    available: true,
    schema: PUSHUP_ESTIMATOR_SCHEMA,
    reason: null,
    estimate(input) {
      const frame = provider(input);
      const result = validateRehab26Frame(frame);
      if (!result.ok) throw new Error(`REHAB24-6 estimate rejected: ${result.error}`);
      return frame;
    },
  };
}

/** The app's estimator: none has been validated, so it is unavailable. */
export const pushupPoseEstimator = createPushupPoseEstimator(null);
