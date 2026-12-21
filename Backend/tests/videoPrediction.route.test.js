const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

const app = require("../src/app.js");
const { predictVideoForm } = require("../src/Controllers/videoPrediction.controller.js");

let server;
let basePort;

test.before(async () => {
  server = app.listen(0);
  await new Promise((resolve) => server.once("listening", resolve));
  basePort = server.address().port;
});

test.after(() => server.close());

const postEmpty = (path) =>
  new Promise((resolve, reject) => {
    const body = "";
    const req = http.request(
      { port: basePort, path, method: "POST", headers: { "Content-Length": 0 } },
      (res) => {
        let data = "";
        res.on("data", (chunk) => (data += chunk));
        res.on("end", () => resolve({ status: res.statusCode, body: JSON.parse(data || "{}") }));
      },
    );
    req.on("error", reject);
    req.end(body);
  });

const mockResponse = () => {
  const res = {
    statusCode: null,
    payload: null,
    status(code) {
      this.statusCode = code;
      return this;
    },
    json(body) {
      this.payload = body;
      return this;
    },
  };
  return res;
};

test("video-predict requires authentication", async () => {
  const response = await postEmpty("/api/workout/video-predict");
  assert.equal(response.status, 401);
  assert.equal(response.body.success, false);
});

test("controller rejects unsupported exercises", async () => {
  const res = mockResponse();
  await predictVideoForm({ body: { exercise: "plank" }, files: [] }, res);
  assert.equal(res.statusCode, 400);
});

test("controller rejects a wrong frame count", async () => {
  const res = mockResponse();
  await predictVideoForm({ body: { exercise: "squat" }, files: [{}] }, res);
  assert.equal(res.statusCode, 400);
  assert.match(res.payload.message, /Exactly 32 frames/);
});

test("controller honours the disable flag", async () => {
  process.env.VIDEO_PREDICTION_ENABLED = "false";
  const res = mockResponse();
  await predictVideoForm({ body: { exercise: "squat" }, files: [] }, res);
  assert.equal(res.statusCode, 503);
  delete process.env.VIDEO_PREDICTION_ENABLED;
});

test("controller reports a missing service configuration as 503", async () => {
  const saved = process.env.VIDEO_ML_SERVICE_URL;
  delete process.env.VIDEO_ML_SERVICE_URL;
  const frames = Array.from({ length: 32 }, (_, i) => ({
    buffer: Buffer.from(`f${i}`),
    mimetype: "image/jpeg",
    originalname: `f${i}.jpg`,
  }));
  const res = mockResponse();
  await predictVideoForm({ body: { exercise: "squat" }, files: frames }, res);
  assert.equal(res.statusCode, 503);
  if (saved) process.env.VIDEO_ML_SERVICE_URL = saved;
});
