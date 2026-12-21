import test from "node:test";
import assert from "node:assert/strict";

import {
  CAMERA_PIPELINES,
  POSE_MODEL_MEDIAPIPE_33,
  getCameraPipeline,
} from "../src/exercises/cameraPipelines.js";

test("squat pipeline preserves MediaPipe-33 and sequence ML", () => {
  const pipeline = getCameraPipeline("Squat");
  assert.equal(pipeline.exercise, "squat");
  assert.equal(pipeline.poseModel, POSE_MODEL_MEDIAPIPE_33);
  assert.equal(pipeline.landmarks, 33);
  assert.equal(pipeline.sequenceSchema, "mediapipe33_xy_16frames");
  assert.equal(pipeline.sequenceMlEnabled, true);
  assert.equal(pipeline.legacyAngleMlEnabled, true);
  assert.equal(pipeline.mlUnavailableMessage, "");
});

test("push-up pipeline refuses the 26-joint model on MediaPipe-33", () => {
  const pipeline = getCameraPipeline("pushup");
  assert.equal(pipeline.exercise, "pushup");
  assert.equal(pipeline.poseModel, POSE_MODEL_MEDIAPIPE_33);
  assert.equal(pipeline.landmarks, 33);
  assert.equal(pipeline.sequenceSchema, "mediapipe33_common13_xy_16frames");
  assert.equal(pipeline.poseEstimatorSchema, "rehab24_6_26joint_xy");
  assert.equal(pipeline.poseEstimatorAvailable, false);
  assert.equal(pipeline.sequenceMlEnabled, true);
  assert.equal(pipeline.legacyAngleMlEnabled, false);
  assert.match(pipeline.mlDisclaimer, /Cross-domain/);
  assert.match(pipeline.mlDisclaimer, /uncalibrated/);
});

test("pipelines are distinct, frozen and exercise-specific", () => {
  assert.notEqual(CAMERA_PIPELINES.squat, CAMERA_PIPELINES.pushup);
  assert.ok(Object.isFrozen(CAMERA_PIPELINES.squat));
  assert.ok(Object.isFrozen(CAMERA_PIPELINES.pushup));
  assert.equal(getCameraPipeline("burpee"), null);
  assert.equal(getCameraPipeline(""), null);
  assert.equal(getCameraPipeline(undefined), null);
});

test("both pipelines use the same single-camera constraints", () => {
  assert.deepEqual(
    CAMERA_PIPELINES.squat.cameraConstraints,
    CAMERA_PIPELINES.pushup.cameraConstraints
  );
  assert.equal(CAMERA_PIPELINES.squat.cameraConstraints.facingMode, "user");
});
