const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

/**
 * Express -> video-inference service transport.
 * Uses a stub HTTP server: no real PyTorch model is touched.
 */
const {
  VideoMlServiceError,
  requestVideoFormPrediction,
  getVideoPredictionUrl,
} = require("../src/Services/videoMl.service.js");

const frame = (index) => ({
  buffer: Buffer.from(`jpeg-frame-${index}`),
  mimetype: "image/jpeg",
  originalname: `frame_${index}.jpg`,
});

const frames = Array.from({ length: 32 }, (_, i) => frame(i));

let stub;
let stubPort;
let lastRawBody = "";
let behaviour = { status: 200, payload: null, delayMs: 0 };

test.before(async () => {
  stub = http.createServer((req, res) => {
    const chunks = [];
    req.on("data", (chunk) => chunks.push(chunk));
    req.on("end", () => {
      lastRawBody = Buffer.concat(chunks).toString("latin1");
      const respond = () => {
        res.statusCode = behaviour.status;
        res.setHeader("Content-Type", "application/json");
        res.end(JSON.stringify(behaviour.payload ?? {}));
      };
      if (behaviour.delayMs) setTimeout(respond, behaviour.delayMs);
      else respond();
    });
  });
  stub.listen(0);
  await new Promise((resolve) => stub.once("listening", resolve));
  stubPort = stub.address().port;
});

test.after(() => stub.close());

test.beforeEach(() => {
  process.env.VIDEO_ML_SERVICE_URL = `http://127.0.0.1:${stubPort}`;
  process.env.VIDEO_ML_SERVICE_SECRET = "test-secret";
  delete process.env.VIDEO_ML_TIMEOUT_MS;
  behaviour = {
    status: 200,
    delayMs: 0,
    payload: {
      exercise: "squat",
      prediction: "correct",
      confidence: 0.8,
      status: "assessed",
      message: "Correct form detected.",
      model_version: "phase3-squat-motion-gru",
      processing_time_ms: 12,
    },
  };
});

test("builds the predict URL from the configured service", () => {
  assert.equal(getVideoPredictionUrl(), `http://127.0.0.1:${stubPort}/api/v1/predict`);
});

test("forwards frames as multipart and returns the validated payload", async () => {
  const result = await requestVideoFormPrediction({ exercise: "squat", frames });
  assert.equal(result.status, "assessed");
  assert.equal(result.prediction, "correct");
  assert.match(lastRawBody, /name="exercise"/);
  assert.match(lastRawBody, /squat/);
  assert.match(lastRawBody, /jpeg-frame-0/);
  assert.equal((lastRawBody.match(/name="frames"/g) || []).length, 32);
});

test("routes push-up requests with the pushup identifier", async () => {
  behaviour.payload.exercise = "pushup";
  await requestVideoFormPrediction({ exercise: "pushup", frames });
  assert.match(lastRawBody, /pushup/);
});

test("maps a malformed service response to 502", async () => {
  behaviour.payload = { hello: "world" };
  await assert.rejects(
    requestVideoFormPrediction({ exercise: "squat", frames }),
    (error) => error instanceof VideoMlServiceError && error.statusCode === 502,
  );
});

test("maps service unavailability to 503", async () => {
  behaviour.status = 503;
  behaviour.payload = { detail: { message: "models are loading" } };
  await assert.rejects(
    requestVideoFormPrediction({ exercise: "squat", frames }),
    (error) => error instanceof VideoMlServiceError && error.statusCode === 503,
  );
});

test("maps an internal 401 to 502 without leaking it", async () => {
  behaviour.status = 401;
  behaviour.payload = { detail: { message: "invalid service credentials" } };
  await assert.rejects(
    requestVideoFormPrediction({ exercise: "squat", frames }),
    (error) => error instanceof VideoMlServiceError && error.statusCode === 502,
  );
});

test("times out slow inference", async () => {
  process.env.VIDEO_ML_TIMEOUT_MS = "100";
  behaviour.delayMs = 300;
  await assert.rejects(
    requestVideoFormPrediction({ exercise: "squat", frames }),
    (error) => error instanceof VideoMlServiceError && error.statusCode === 504,
  );
});

test("rejects when the service URL is not configured", async () => {
  delete process.env.VIDEO_ML_SERVICE_URL;
  await assert.rejects(
    requestVideoFormPrediction({ exercise: "squat", frames }),
    (error) => error instanceof VideoMlServiceError && error.statusCode === 503,
  );
});
