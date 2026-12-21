const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

const app = require("../src/app.js");
const { validateSequenceFrames } = require("../src/Controllers/formPrediction.controller.js");

let server; let basePort; let stub; let stubPort; let stubHandler;

const squatFrames = () => Array.from({ length: 16 }, () =>
  Array.from({ length: 33 }, () => [0.5, 0.5]));

test.before(async () => {
  stub = http.createServer((req, res) => {
    let raw = "";
    req.on("data", (c) => { raw += c; });
    req.on("end", () => {
      if (stubHandler) return stubHandler(req, res, raw);
      const payload = JSON.parse(raw || "{}");
      const exercise = req.url.includes("pushup") ? "pushup" : "squat";
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ exercise, prediction: "incorrect", label: 0,
        probability_correct: 0.21, calibrated: false, model: "stub",
        input_schema: "stub_schema" }));
    });
  });
  await new Promise((r) => stub.listen(0, r));
  stubPort = stub.address().port;
  process.env.ML_SERVICE_URL = `http://127.0.0.1:${stubPort}`;
  process.env.ML_SERVICE_SECRET = "";

  server = app.listen(0);
  await new Promise((r) => server.once("listening", r));
  basePort = server.address().port;
});
test.after(() => { server.close(); stub.close(); });

const post = (path, payload) => new Promise((resolve, reject) => {
  const body = typeof payload === "string" ? payload : JSON.stringify(payload);
  const req = http.request({ port: basePort, path, method: "POST",
    headers: { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(body) } },
  (res) => {
    let d = ""; res.on("data", (c) => { d += c; });
    res.on("end", () => { let p = null; try { p = JSON.parse(d); } catch {} resolve({ status: res.statusCode, body: p }); });
  });
  req.on("error", reject); req.end(body);
});

// ---- pure validation ----
test("validate: accepts a complete squat sequence", () => {
  assert.ok(validateSequenceFrames({ frames: squatFrames() }, "squat").frames);
});
test("validate: rejects wrong frame count, landmark count, exercise and non-finite values", () => {
  assert.ok(validateSequenceFrames({ frames: squatFrames().slice(0, 15) }, "squat").error);
  assert.ok(validateSequenceFrames({ frames: squatFrames() }, "pushup").error);
  assert.ok(validateSequenceFrames({ frames: squatFrames() }, "plank").error);
  assert.ok(validateSequenceFrames({}, "squat").error);
  const bad = squatFrames(); bad[3][5][0] = NaN;
  assert.ok(validateSequenceFrames({ frames: bad }, "squat").error);
  const inf = squatFrames(); inf[0][0][1] = Infinity;
  assert.ok(validateSequenceFrames({ frames: inf }, "squat").error);
  const short = squatFrames(); short[0][0] = [0.5];
  assert.ok(validateSequenceFrames({ frames: short }, "squat").error);
});

// ---- route tests against the stub ML service ----
test("route: squat sequence returns the ML prediction", async () => {
  const r = await post("/api/workout/predict_sequence/squat", { frames: squatFrames() });
  assert.equal(r.status, 200);
  assert.equal(r.body.exercise, "squat");
  assert.equal(r.body.prediction, "incorrect");
  assert.equal(r.body.label, 0);
  assert.ok(r.body.probability_correct >= 0 && r.body.probability_correct <= 1);
});
test("route: invalid payload is rejected with 400 before reaching the ML service", async () => {
  const r = await post("/api/workout/predict_sequence/squat", { frames: squatFrames().slice(0, 2) });
  assert.equal(r.status, 400);
});
test("route: unknown exercise is rejected", async () => {
  const r = await post("/api/workout/predict_sequence/burpee", { frames: squatFrames() });
  assert.equal(r.status, 400);
});
test("route: ML service validation error maps to 422", async () => {
  stubHandler = (req, res) => { res.statusCode = 422; res.end(JSON.stringify({ detail: "bad" })); };
  const r = await post("/api/workout/predict_sequence/squat", { frames: squatFrames() });
  assert.equal(r.status, 422);
  stubHandler = null;
});
test("route: ML service down maps to 503", async () => {
  process.env.ML_SERVICE_URL = "http://127.0.0.1:1";
  const r = await post("/api/workout/predict_sequence/squat", { frames: squatFrames() });
  assert.equal(r.status, 503);
  process.env.ML_SERVICE_URL = `http://127.0.0.1:${stubPort}`;
});
