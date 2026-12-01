/**
 * Feedback engine for SIFRA AI's AI coach.
 *
 * This module takes form assessment results from formAssessmentByExercise.js
 * and produces coaching feedback. It implements:
 *
 * 1. Priority ordering: critical > warning > correct
 * 2. State-change gating: only speaks when feedback changes
 * 3. Recovery tracking: same fault can reappear after genuine recovery
 * 4. Neutral encouragement: positive feedback when form is good
 * 5. Cooldown: prevents rapid-fire switching between similar messages
 *
 * The engine is stateless per instance — create one instance per workout
 * session and call update() on every camera frame.
 *
 * The engine does NOT speak audio itself. It returns a feedback decision
 * object that the caller (Camerafeed) passes to useVoiceCoach.
 */

import { CORRECT_LABEL_BY_EXERCISE } from "./coaching.js";

/**
 * Feedback decision returned by the engine.
 *
 * @typedef {object} FeedbackDecision
 * @property {boolean} announce - Whether to speak this feedback
 * @property {string|null} label - Form label (e.g. "knees_caving", "hips_sagging")
 * @property {string|null} message - Spoken message
 * @property {string|null} reason - Internal reason for debugging
 * @property {string|null} severity - "correct" | "warning" | "critical"
 * @property {object|null} evidence - Measured values supporting the feedback
 * @property {string} exercise - The exercise this feedback is for
 */

/**
 * Severity priority order. Lower number = higher priority.
 */
const SEVERITY_PRIORITY = {
  correct: 3,
  warning: 2,
  critical: 1,
};

/**
 * Minimum time (ms) between speaking the same message again after recovery.
 * Prevents the same fault from being announced immediately after recovery
 * if the user slips back into it quickly.
 */
const RECOVERY_COOLDOWN_MS = 3000;

/**
 * Creates a feedback engine instance.
 *
 * @param {object} [options]
 * @param {Function} [options.now] - Inject clock for testing
 * @returns {Object} Feedback engine with update() method
 */
export function createFeedbackEngine({ now = () => Date.now() } = {}) {
  // State tracking
  let lastAnnouncedLabel = null;
  let lastAnnouncedSeverity = null;
  let lastAnnouncedTime = null;
  let lastFaultLabel = null; // Last fault label that was announced
  let faultRecoveryTicks = 0; // Consecutive correct ticks since last fault

  /**
   * Determine if a fault is eligible to be announced again.
   *
   * A fault can be re-announced if:
   * - It's a different label than the last announced fault, OR
   *   It's the same label but enough time has passed since recovery
   */
  function canAnnounceFault(label, severity, timestamp) {
    // Different label — always announce
    if (label !== lastFaultLabel) {
      return true;
    }

    // Same label — check if enough time has passed since recovery
    if (lastAnnouncedTime === null) {
      return true;
    }

    const timeSinceLastAnnounce = timestamp - lastAnnouncedTime;
    return timeSinceLastAnnounce >= RECOVERY_COOLDOWN_MS;
  }

  /**
   * Process a form assessment and produce a feedback decision.
   *
   * @param {object|null} assessment - Result from assessForm() or null
   * @param {object} params - { exercise, timestamp? }
   * @returns {FeedbackDecision}
   */
  function update(assessment, { exercise, timestamp = now() } = {}) {
    // No assessment available — cannot give feedback
    if (!assessment) {
      // Track recovery: if we were previously announcing a fault and now
      // nothing is wrong, count this as a recovery tick
      if (lastFaultLabel !== null) {
        faultRecoveryTicks += 1;
        // After 3 consecutive clean ticks, reset the fault so it can be
        // announced again if it returns
        if (faultRecoveryTicks >= 3) {
          lastFaultLabel = null;
          faultRecoveryTicks = 0;
        }
      }
      return {
        announce: false,
        label: null,
        message: null,
        reason: "no_assessment",
        severity: null,
        evidence: null,
        exercise: exercise || null,
      };
    }

    const { label, severity, evidence } = assessment;

    // No actionable feedback (e.g. standing between reps)
    if (!label) {
      // Track recovery: if we were previously announcing a fault and now
      // nothing is wrong, count this as a recovery tick
      if (lastFaultLabel !== null) {
        faultRecoveryTicks += 1;
        // After 3 consecutive clean ticks, reset the fault so it can be
        // announced again if it returns
        if (faultRecoveryTicks >= 3) {
          lastFaultLabel = null;
          faultRecoveryTicks = 0;
        }
      }
      return {
        announce: false,
        label: null,
        message: null,
        reason: "no_actionable_feedback",
        severity: null,
        evidence: null,
        exercise,
      };
    }

    // We have a valid assessment. Determine if we should announce it.
    const isCorrect = severity === "correct";
    const isFault = severity === "warning" || severity === "critical";

    // Decide whether to announce
    let shouldAnnounce = false;
    let announceReason = null;

    if (isCorrect) {
      // Correct form: announce only if we were previously announcing a fault
      // (to acknowledge recovery), or if we haven't announced anything yet
      if (lastFaultLabel !== null) {
        shouldAnnounce = true;
        announceReason = "recovery";
      }
      // Otherwise stay silent — no need to constantly say "good form"
    } else if (isFault) {
      // Fault: announce if different from last, or if enough time passed
      shouldAnnounce = canAnnounceFault(label, severity, timestamp);
      announceReason = shouldAnnounce ? "fault" : "repeat_suppressed";
    }

    // If not announcing, return silently
    if (!shouldAnnounce) {
      return {
        announce: false,
        label: lastAnnouncedLabel, // Keep showing last label on HUD
        message: null,
        reason: announceReason || "repeat_suppressed",
        severity: lastAnnouncedSeverity,
        evidence: null,
        exercise,
      };
    }

    // Build the message
    const message = buildMessage(assessment, exercise);

    // Update tracking state
    lastAnnouncedLabel = label;
    lastAnnouncedSeverity = severity;
    lastAnnouncedTime = timestamp;

    if (isFault) {
      lastFaultLabel = label;
      faultRecoveryTicks = 0;
    } else {
      faultRecoveryTicks += 1;
      if (faultRecoveryTicks >= 3) {
        lastFaultLabel = null;
        faultRecoveryTicks = 0;
      }
    }

    return {
      announce: true,
      label,
      message,
      reason: announceReason,
      severity,
      evidence,
      exercise,
    };
  }

  /**
   * Build the spoken message from an assessment.
   */
  function buildMessage(assessment) {
    const { label } = assessment;

    // Use the assessment's built-in message if it has one
    if (assessment.message) {
      return assessment.message;
    }

    // Fallback: build from label
    const labelMessages = {
      correct: "Great form. Keep going.",
      shallow: "Lower your hips a little further.",
      forward_lean: "Keep your chest more upright.",
      knees_caving: "Keep your knees aligned with your toes.",
      heels_lifting: "Keep your heels firmly on the ground.",
      rounded_back: "Maintain a neutral spine.",
      pushup_correct: "Great push-up form. Keep going.",
      pushup_elbow_flare: "Keep your elbows closer to your body.",
      pushup_body_sag: "Keep your body straight.",
      pushup_hips_high: "Lower your hips into a straight line.",
      plank_correct: "Great plank form. Keep holding.",
      plank_hips_high: "Lower your hips slightly.",
      plank_hips_low: "Raise your hips slightly.",
    };

    return labelMessages[label] || "Keep going.";
  }

  /**
   * Get the current state without advancing it.
   */
  function getState() {
    return {
      lastAnnouncedLabel,
      lastAnnouncedSeverity,
      lastAnnouncedTime,
      lastFaultLabel,
      faultRecoveryTicks,
    };
  }

  /**
   * Reset the engine state (e.g. when exercise changes).
   */
  function reset() {
    lastAnnouncedLabel = null;
    lastAnnouncedSeverity = null;
    lastAnnouncedTime = null;
    lastFaultLabel = null;
    faultRecoveryTicks = 0;
  }

  return { update, getState, reset };
}
