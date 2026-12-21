import test from "node:test";
import assert from "node:assert/strict";

import {
  PUSHUP_ESTIMATOR_SCHEMA,
  PUSHUP_ESTIMATOR_UNAVAILABLE,
  REHAB24_6_JOINTS,
  createPushupPoseEstimator,
  pushupPoseEstimator,
  validateRehab26Frame,
} from "../src/exercises/pushupPoseEstimator.js";

const validFrame = () => REHAB24_6_JOINTS.map((_, index) => [0.1 + index * 0.01, 0.2, 0.9]);

test("REHAB24-6 schema is the authoritative 26-joint list", () => {
  assert.equal(REHAB24_6_JOINTS.length, 26);
  assert.equal(REHAB24_6_JOINTS[1], "Spine");
  assert.equal(REHAB24_6_JOINTS[25], "RightToeBase_end");
  assert.equal(PUSHUP_ESTIMATOR_SCHEMA, "rehab24_6_26joint_xy");
});

test("a genuine 26-joint frame validates", () => {
  assert.deepEqual(validateRehab26Frame(validFrame()), { ok: true });
});

test("MediaPipe-33 frames are refused explicitly", () => {
  const frame = Array.from({ length: 33 }, () => [0.5, 0.5, 0.9]);
  const result = validateRehab26Frame(frame);
  assert.equal(result.ok, false);
  assert.match(result.error, /MediaPipe-33/);
  assert.match(result.error, /fabricate/);
});

test("missing joints, non-finite coordinates and bad confidence are rejected", () => {
  assert.equal(validateRehab26Frame(validFrame().slice(0, 25)).ok, false);
  const nan = validFrame();
  nan[3] = [Number.NaN, 0.5];
  assert.equal(validateRehab26Frame(nan).ok, false);
  const low = validFrame();
  low[0] = [0.1, 0.1, 0.2];
  assert.equal(validateRehab26Frame(low, { minConfidence: 0.5 }).ok, false);
  const badConfidence = validFrame();
  badConfidence[0] = [0.1, 0.1, 2];
  assert.equal(validateRehab26Frame(badConfidence).ok, false);
});

test("without a provider the estimator is unavailable and never falls back", () => {
  assert.equal(pushupPoseEstimator.available, false);
  assert.equal(pushupPoseEstimator.reason.code, PUSHUP_ESTIMATOR_UNAVAILABLE.code);
  assert.equal(pushupPoseEstimator.estimate([[0, 0]]), null);

  const explicit = createPushupPoseEstimator(null);
  assert.equal(explicit.available, false);
});

test("a provider must return a valid REHAB24-6 frame", () => {
  const estimator = createPushupPoseEstimator(() => validFrame());
  assert.equal(estimator.available, true);
  assert.equal(estimator.estimate({}).length, 26);

  const invalid = createPushupPoseEstimator(() =>
    Array.from({ length: 33 }, () => [0.5, 0.5])
  );
  assert.throws(() => invalid.estimate({}), /REHAB24-6 estimate rejected/);
});
