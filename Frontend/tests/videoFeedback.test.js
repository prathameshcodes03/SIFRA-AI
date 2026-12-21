import test from "node:test";
import assert from "node:assert/strict";

import {
  describeVideoAssessment,
  describeVideoError,
  isVideoAssessable,
  VIDEO_ASSESSMENT_STATUS,
} from "../src/exercises/videoFeedback.js";

/**
 * Confidence-aware feedback contract.
 * The classifier is binary: it never yields detailed biomechanical advice.
 */

const payload = (over = {}) => ({
  exercise: "squat",
  prediction: "correct",
  confidence: 0.8,
  status: "assessed",
  message: "Correct form detected.",
  ...over,
});

test("only squat and push-up are video-assessable", () => {
  assert.equal(isVideoAssessable("squat"), true);
  assert.equal(isVideoAssessable("pushup"), true);
  assert.equal(isVideoAssessable("plank"), false);
  assert.equal(isVideoAssessable("lunges"), false);
});

test("assessed correct maps to positive feedback", () => {
  const result = describeVideoAssessment(payload());
  assert.equal(result.status, VIDEO_ASSESSMENT_STATUS.ASSESSED);
  assert.equal(result.tone, "positive");
  assert.equal(result.title, "Good form");
});

test("assessed incorrect maps to negative feedback", () => {
  const result = describeVideoAssessment(payload({ prediction: "incorrect", message: "Incorrect form detected." }));
  assert.equal(result.tone, "negative");
  assert.equal(result.title, "Form issue detected");
});

test("uncertain hides the verdict and asks for a retry", () => {
  const result = describeVideoAssessment(payload({ status: "uncertain", prediction: null, confidence: 0.55 }));
  assert.equal(result.status, VIDEO_ASSESSMENT_STATUS.UNCERTAIN);
  assert.equal(result.tone, "neutral");
  assert.match(result.message, /Unable to assess confidently/);
});

test("a malformed payload is an error, not a verdict", () => {
  assert.equal(describeVideoAssessment(null).status, VIDEO_ASSESSMENT_STATUS.ERROR);
  assert.equal(describeVideoAssessment({ status: "assessed" }).status, VIDEO_ASSESSMENT_STATUS.ERROR);
  assert.equal(describeVideoAssessment(payload({ prediction: "maybe" })).status, VIDEO_ASSESSMENT_STATUS.ERROR);
});

test("errors map to recoverable messages", () => {
  assert.match(describeVideoError(401).message, /sign in/i);
  assert.match(describeVideoError(503).message, /temporarily unavailable/i);
  assert.match(describeVideoError(504).message, /took too long/i);
  assert.match(describeVideoError(undefined).message, /try again/i);
});
