const test = require("node:test");
const assert = require("node:assert/strict");

/**
 * Real round trip Express service layer -> running Python video service.
 * Validates the one seam the stub tests cannot: Node multipart/form-data
 * parsing by FastAPI.
 *
 * Skipped unless VIDEO_E2E_URL points at a running service, e.g.:
 *   VIDEO_E2E_URL=http://127.0.0.1:8765 VIDEO_E2E_SECRET=dev-secret node --test tests/videoE2E.test.js
 */
const { requestVideoFormPrediction } = require("../src/Services/videoMl.service.js");

// 224x224 JPEG, generated once (a moving rectangle is not needed to test
// transport; the real-video replay lives in video_service/scripts).
const FRAME_B64 =
  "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";

const enabled = Boolean(process.env.VIDEO_E2E_URL);

test("real video service round trip (squat + pushup)", { skip: !enabled && "VIDEO_E2E_URL not set" }, async () => {
  process.env.VIDEO_ML_SERVICE_URL = process.env.VIDEO_E2E_URL;
  process.env.VIDEO_ML_SERVICE_SECRET = process.env.VIDEO_E2E_SECRET || "dev-secret";

  const jpeg = Buffer.from(FRAME_B64, "base64");
  const frames = Array.from({ length: 32 }, (_, i) => ({
    buffer: jpeg,
    mimetype: "image/jpeg",
    originalname: `frame_${i}.jpg`,
  }));

  for (const exercise of ["squat", "pushup"]) {
    const result = await requestVideoFormPrediction({ exercise, frames });
    assert.equal(result.exercise, exercise);
    assert.ok(["assessed", "uncertain"].includes(result.status));
    assert.ok(result.confidence >= 0.5);
    assert.match(result.model_version, /^phase3-/);
  }
});
