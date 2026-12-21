/**
 * Maps the video-assessment API response to UI feedback.
 *
 * Pure, so it can be tested without React or a network. The classifier only
 * predicts the trained correct/incorrect classes - it never yields detailed
 * biomechanical corrections, and this module must not invent any.
 */
export const VIDEO_ASSESSMENT_STATUS = {
  IDLE: "idle",
  ANALYZING: "analyzing",
  ASSESSED: "assessed",
  UNCERTAIN: "uncertain",
  ERROR: "error",
};

const UNCERTAIN_MESSAGE =
  "Unable to assess confidently. Please repeat the movement or adjust your camera.";

export const isVideoAssessable = (exercise) =>
  exercise === "squat" || exercise === "pushup";

export function describeVideoAssessment(payload) {
  if (!payload || typeof payload !== "object") {
    return {
      status: VIDEO_ASSESSMENT_STATUS.ERROR,
      tone: "neutral",
      title: "Assessment unavailable",
      message: "No assessment was returned. Please try again.",
    };
  }

  if (payload.status === "uncertain") {
    return {
      status: VIDEO_ASSESSMENT_STATUS.UNCERTAIN,
      tone: "neutral",
      title: "Assessment uncertain",
      // Always the canonical wording: a message that contradicts the status
      // (e.g. a stale "Correct form detected.") must never be shown.
      message: UNCERTAIN_MESSAGE,
    };
  }

  if (payload.status === "assessed" && payload.prediction === "correct") {
    return {
      status: VIDEO_ASSESSMENT_STATUS.ASSESSED,
      tone: "positive",
      title: "Good form",
      message: payload.message || "Correct form detected.",
    };
  }

  if (payload.status === "assessed" && payload.prediction === "incorrect") {
    return {
      status: VIDEO_ASSESSMENT_STATUS.ASSESSED,
      tone: "negative",
      title: "Form issue detected",
      message: payload.message || "Incorrect form detected.",
    };
  }

  return {
    status: VIDEO_ASSESSMENT_STATUS.ERROR,
    tone: "neutral",
    title: "Assessment unavailable",
    message: "The assessment could not be interpreted. Please try again.",
  };
}

export function describeVideoError(statusCode) {
  if (statusCode === 401) {
    return {
      status: VIDEO_ASSESSMENT_STATUS.ERROR,
      tone: "neutral",
      title: "Sign-in required",
      message: "Please sign in again to use video assessment.",
    };
  }
  if (statusCode === 503) {
    return {
      status: VIDEO_ASSESSMENT_STATUS.ERROR,
      tone: "neutral",
      title: "Assessment unavailable",
      message: "The assessment service is temporarily unavailable. Please try again shortly.",
    };
  }
  if (statusCode === 504) {
    return {
      status: VIDEO_ASSESSMENT_STATUS.ERROR,
      tone: "neutral",
      title: "Assessment timed out",
      message: "The analysis took too long. Please try again.",
    };
  }
  return {
    status: VIDEO_ASSESSMENT_STATUS.ERROR,
    tone: "neutral",
    title: "Assessment failed",
    message: "Could not analyze this movement. Please try again.",
  };
}
