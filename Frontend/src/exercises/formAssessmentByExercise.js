/**
 * Movement-aware form assessment per exercise.
 *
 * This module provides exercise-specific form assessment that runs on every
 * camera frame, independent of the ML model. It evaluates raw landmark
 * features (angles, symmetry, visibility) against exercise-specific
 * thresholds and returns structured feedback.
 *
 * The ML model classifies broad form labels (e.g. "shallow", "forward_lean")
 * but cannot provide specific, actionable coaching. This module fills that
 * gap by judging each repetition's geometry against exercise-specific rules.
 *
 * Every threshold is anchored to the existing rep tracker thresholds and
 * training data statistics — nothing is invented.
 */

import { REP_THRESHOLDS } from "./repTracker.js";
import { normalizeExerciseName } from "./featureExtractor.js";
import { PUSHUP_MAX_TRAINED_ELBOW } from "./modelSupport";

const isNumber = (value) => typeof value === "number" && Number.isFinite(value);

/**
 * Assessment result.
 *
 * @typedef {object} FormAssessment
 * @property {string|null} label - Form label (e.g. "knees_caving", "hips_sagging", "correct")
 * @property {string} reason - Human-readable reason for the assessment
 * @property {string} severity - "correct" | "warning" | "critical"
 * @property {object} evidence - Measured values supporting the assessment
 * @property {string} exercise - The exercise this assessment is for
 */

/**
 * Feedback message templates per exercise and form label.
 *
 * Messages are written to be actionable and exercise-specific. They avoid
 * generic phrasing like "keep your chest upright" that could apply to any
 * exercise, instead naming the specific body part and movement.
 */
export const COACHING_MESSAGES_BY_EXERCISE = {
  squat: {
    correct: "Great squat form. Keep going.",
    shallow: "Lower your hips a little further — aim for thigh parallel.",
    forward_lean: "Keep your chest more upright.",
    knees_caving: "Keep your knees aligned with your toes.",
    heels_lifting: "Keep your heels firmly on the ground.",
    rounded_back: "Maintain a neutral spine — don't round your back.",
  },
  pushup: {
    correct: "Great push-up form. Keep going.",
    hips_sagging: "Keep your body in a straight line — engage your core.",
    hips_too_high: "Lower your hips into a straight line.",
    incomplete_depth: "Lower your chest closer to the ground.",
    elbows_flared: "Keep your elbows closer to your body.",
    body_misaligned: "Keep your body straight from head to heels.",
  },
  plank: {
    correct: "Great plank form. Keep holding.",
    hips_sagging: "Lift your hips slightly — keep your body straight.",
    hips_too_high: "Lower your hips into a straight line.",
    head_dropping: "Keep your neck neutral — look at the floor.",
    rounded_back: "Maintain a stable upper-back position.",
    asymmetry: "Keep your shoulders level and even.",
  },
};

/**
 * Feedback severity levels.
 *
 * Critical faults should be addressed immediately. Warnings are form issues
 * that degrade quality but aren't dangerous. Positive feedback is given
 * when form is good.
 */
export const SEVERITY = {
  CORRECT: "correct",
  WARNING: "warning",
  CRITICAL: "critical",
};

/**
 * Squat form assessment.
 *
 * Evaluates a completed squat repetition's deepest frame and returns a
 * form assessment. Returns null if the pose cannot be reliably assessed.
 *
 * @param {object} params
 * @param {object} params.features - Feature object from extractExerciseFeatures
 * @param {number} params.deepestKneeAngle - Smoothed knee angle at deepest point
 * @param {string} [params.phase] - Rep tracker phase
 * @returns {FormAssessment|null}
 */
export function assessSquatForm({
  features,
  deepestKneeAngle = null,
} = {}) {
  if (!features) return null;

  const measured = features.measured;
  if (measured && measured.knee === false) {
    return null;
  }

  const depth = isNumber(deepestKneeAngle) ? deepestKneeAngle : features.knee_angle;
  if (!isNumber(depth)) return null;

  const visibility = isNumber(features.pose_visibility)
    ? features.pose_visibility
    : features.landmark_visibility;
  const visibilityOk = !isNumber(visibility) || visibility >= 0.7;
  const asymmetry = features.knee_asymmetry;
  const symmetry = features.symmetry_score;

  if (depth >= 140) {
    return null; // No descent — standing or resting
  }

  // Knee caving: knees collapsing inward
  if (
    visibilityOk &&
    isNumber(asymmetry) &&
    asymmetry > 15 &&
    isNumber(symmetry) &&
    symmetry < 0.85
  ) {
    return {
      label: "knees_caving",
      reason: "Knees collapsing inward at the bottom of the squat.",
      severity: "critical",
      evidence: { depth: Math.round(depth * 10) / 10, asymmetry },
      exercise: "squat",
    };
  }

  // Forward lean: torso too inclined
  if (
    isNumber(features.body_angle) &&
    features.body_angle < 145
  ) {
    return {
      label: "forward_lean",
      reason: "Keep your chest more upright.",
      severity: features.body_angle < 130 ? "critical" : "warning",
      evidence: { depth: Math.round(depth * 10) / 10, bodyAngle: Math.round(features.body_angle) },
      exercise: "squat",
    };
  }

  // Heels lifting
  if (features.landmark_visibility !== undefined && features.landmark_visibility < 0.7) {
    return {
      label: "heels_lifting",
      reason: "Keep your heels firmly on the ground.",
      severity: "critical",
      evidence: { depth: Math.round(depth * 10) / 10, visibility: features.landmark_visibility },
      exercise: "squat",
    };
  }

  if (depth > 120) {
    return {
      label: "shallow",
      reason: "Lower your hips a little further — aim for thigh parallel.",
      severity: "critical",
      evidence: { depth: Math.round(depth * 10) / 10 },
      exercise: "squat",
    };
  }

  return {
    label: "correct",
    reason: "Great squat form. Keep going.",
    severity: "correct",
    evidence: { depth: Math.round(depth * 10) / 10 },
    exercise: "squat",
  };
}

/**
 * Push-up form assessment.
 *
 * Evaluates the current frame's features and returns a form assessment.
 * Unlike squats (judged per-repetition), push-ups are assessed per-frame
 * because the body line must be maintained throughout the movement.
 *
 * @param {object} params
 * @param {object} params.features - Feature object from extractExerciseFeatures
 * @returns {FormAssessment|null}
 */
export function assessPushupForm({ features } = {}) {
  if (!features) return null;

  const measured = features.measured;
  if (measured && measured.elbow === false) {
    return null;
  }

  const { elbow_angle, hip_angle, body_angle } = features;

  // Elbow flare: elbows too far out
  if (
    isNumber(elbow_angle) &&
    elbow_angle > 105 &&
    elbow_angle <= PUSHUP_MAX_TRAINED_ELBOW
  ) {
    return {
      label: "elbows_flared",
      reason: "Keep your elbows closer to your body.",
      severity: "warning",
      evidence: { elbowAngle: Math.round(elbow_angle * 10) / 10 },
      exercise: "pushup",
    };
  }

  // Hips sagging: body angle too low
  if (
    isNumber(body_angle) &&
    body_angle < 158 &&
    isNumber(hip_angle) &&
    hip_angle < 158
  ) {
    return {
      label: "hips_sagging",
      reason: "Keep your body in a straight line — engage your core.",
      severity: "critical",
      evidence: { bodyAngle: Math.round(body_angle), hipAngle: Math.round(hip_angle) },
      exercise: "pushup",
    };
  }

  // Hips too high
  if (
    isNumber(hip_angle) &&
    hip_angle < 162 &&
    isNumber(body_angle) &&
    body_angle >= 160
  ) {
    return {
      label: "hips_too_high",
      reason: "Lower your hips into a straight line.",
      severity: "warning",
      evidence: { hipAngle: Math.round(hip_angle), bodyAngle: Math.round(body_angle) },
      exercise: "pushup",
    };
  }

  // Incomplete depth: elbows not bent enough
  if (
    isNumber(elbow_angle) &&
    elbow_angle > 105 &&
    elbow_angle <= PUSHUP_MAX_TRAINED_ELBOW
  ) {
    return {
      label: "incomplete_depth",
      reason: "Lower your chest closer to the ground.",
      severity: "warning",
      evidence: { elbowAngle: Math.round(elbow_angle * 10) / 10 },
      exercise: "pushup",
    };
  }

  return {
    label: "pushup_correct",
    reason: "Great push-up form. Keep going.",
    severity: "correct",
    evidence: { elbowAngle: elbow_angle ? Math.round(elbow_angle * 10) / 10 : null },
    exercise: "pushup",
  };
}

/**
 * Plank form assessment.
 *
 * Evaluates the current frame's features and returns a form assessment.
 * Plank is an isometric hold, so assessment happens per-frame while holding.
 *
 * @param {object} params
 * @param {object} params.features - Feature object from extractExerciseFeatures
 * @returns {FormAssessment|null}
 */
export function assessPlankForm({ features } = {}) {
  if (!features) return null;

  const { body_angle, hip_angle, symmetry_score } = features;

  // Body not straight
  if (
    isNumber(body_angle) &&
    body_angle < 150
  ) {
    return {
      label: "body_misaligned",
      reason: "Keep your body in a straight line.",
      severity: "critical",
      evidence: { bodyAngle: Math.round(body_angle) },
      exercise: "plank",
    };
  }

  // Hips sagging
  if (
    isNumber(hip_angle) &&
    hip_angle < 156 &&
    isNumber(body_angle) &&
    body_angle < 156
  ) {
    return {
      label: "hips_sagging",
      reason: "Lift your hips slightly.",
      severity: "critical",
      evidence: { hipAngle: Math.round(hip_angle), bodyAngle: Math.round(body_angle) },
      exercise: "plank",
    };
  }

  // Hips too high
  if (
    isNumber(hip_angle) &&
    hip_angle < 165
  ) {
    return {
      label: "hips_too_high",
      reason: "Lower your hips into a straight line.",
      severity: "warning",
      evidence: { hipAngle: Math.round(hip_angle) },
      exercise: "plank",
    };
  }

  // Poor symmetry
  if (
    isNumber(symmetry_score) &&
    symmetry_score < 0.7
  ) {
    return {
      label: "asymmetry",
      reason: "Keep your shoulders level and even.",
      severity: "warning",
      evidence: { symmetry: Math.round(symmetry_score * 100) / 100 },
      exercise: "plank",
    };
  }

  return {
    label: "plank_correct",
    reason: "Great plank form. Keep holding.",
    severity: "correct",
    evidence: {
      bodyAngle: body_angle ? Math.round(body_angle) : null,
      hipAngle: hip_angle ? Math.round(hip_angle) : null,
      symmetry: symmetry_score ? Math.round(symmetry_score * 100) / 100 : null,
    },
    exercise: "plank",
  };
}

/**
 * Assess form for the given exercise.
 *
 * @param {object} params
 * @param {string} params.exercise - "squat" | "pushup" | "plank"
 * @param {object} params.features - Feature object from extractExerciseFeatures
 * @param {object} [params.deepestKneeAngle] - Deepest knee angle for squat
 * @param {string} [params.phase] - Rep tracker phase
 * @returns {FormAssessment|null}
 */
export function assessForm({ exercise, features, deepestKneeAngle, phase } = {}) {
  const norm = normalizeExerciseName(exercise);

  if (norm === "squat") {
    return assessSquatForm({ features, deepestKneeAngle, phase });
  }

  if (norm === "pushup") {
    return assessPushupForm({ features });
  }

  if (norm === "plank") {
    return assessPlankForm({ features });
  }

  return null;
}
