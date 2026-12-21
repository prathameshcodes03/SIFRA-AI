import test from "node:test";
import assert from "node:assert/strict";

import {
  SEQUENCE_FRAMES,
  createLandmarkBuffer,
  createSequenceAssessor,
  submitSequence,
} from "../src/exercises/sequenceAssessment.js";

const frame33 = (v = 0) => Array.from({ length: 33 }, (_, i) => [0.1 + i * 0.001, 0.2 + v]);
const frames33 = () => Array.from({ length: SEQUENCE_FRAMES }, (_, i) => frame33(i));

// ---------------------------------------------------------------- buffer
test("buffer accepts valid frames and fills to 16", () => {
  const buf = createLandmarkBuffer({ landmarks: 33 });
  for (let i = 0; i < SEQUENCE_FRAMES; i += 1) assert.equal(buf.push(frame33(i)), true);
  assert.equal(buf.isFull, true);
  assert.equal(buf.snapshot().length, SEQUENCE_FRAMES);
});

test("buffer keeps only the last frames (ring behaviour)", () => {
  const buf = createLandmarkBuffer({ landmarks: 33 });
  for (let i = 0; i < 20; i += 1) buf.push(frame33(i));
  const snap = buf.snapshot();
  assert.equal(snap.length, SEQUENCE_FRAMES);
  assert.equal(snap[snap.length - 1][0][1], 0.2 + 19);
});

test("buffer rejects wrong landmark count and non-finite values", () => {
  const buf = createLandmarkBuffer({ landmarks: 33 });
  assert.equal(buf.push(frame33().slice(0, 32)), false);
  const bad = frame33(); bad[4] = [Number.NaN, 0.5];
  assert.equal(buf.push(bad), false);
  const short = frame33(); short[0] = [0.5];
  assert.equal(buf.push(short), false);
  assert.equal(buf.size, 0);
});

// ---------------------------------------------------------------- submit
const okFetch = (calls, body = { exercise: "squat", prediction: "incorrect", label: 0, probability_correct: 0.22, calibrated: false, model: "XGBClassifier" }) =>
  async (url, opts) => {
    calls.push({ url, opts });
    return { ok: true, status: 200, json: async () => body };
  };

test("valid squat sequence posted exactly once with correct URL and body", async () => {
  const calls = [];
  const sent = new Set();
  const r = await submitSequence({ exercise: "squat", frames: frames33(), sequenceKey: "p1_rep1_cam1",
    fetchImpl: okFetch(calls), sentKeys: sent });
  assert.equal(r.status, "ok");
  assert.equal(r.result.prediction, "incorrect");
  assert.equal(r.result.uncertain, false); // 0.22 is outside the 0.4-0.6 band
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/workout/predict_sequence/squat");
  const body = JSON.parse(calls[0].opts.body);
  assert.equal(body.frames.length, SEQUENCE_FRAMES);
});

test("duplicate sequence key is not submitted twice", async () => {
  const calls = [];
  const sent = new Set();
  const args = { exercise: "squat", frames: frames33(), sequenceKey: "dup", fetchImpl: okFetch(calls), sentKeys: sent };
  await submitSequence(args);
  const second = await submitSequence(args);
  assert.equal(second.status, "duplicate");
  assert.equal(calls.length, 1);
});

test("push-up MediaPipe sequence posts to the separate MP33 endpoint", async () => {
  const calls = [];
  const sent = new Set();
  const r = await submitSequence({
    exercise: "pushup",
    frames: frames33(),
    sequenceKey: "pushup_rep1",
    sentKeys: sent,
    fetchImpl: okFetch(calls, {
      exercise: "pushup", prediction: "correct", label: 1,
      probability_correct: 0.8, calibrated: false,
      input_schema: "mediapipe33_common13_xy_16frames", cross_domain: true,
    }),
  });
  assert.equal(r.status, "ok");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/workout/predict_pushup_mp33_sequence");
  assert.equal(r.result.crossDomain, true);
  assert.equal(r.result.inputSchema, "mediapipe33_common13_xy_16frames");
});

test("invalid frames are rejected without calling fetch", async () => {
  const calls = [];
  const r = await submitSequence({ exercise: "squat", frames: frames33().slice(0, 10), sequenceKey: "x", fetchImpl: okFetch(calls) });
  assert.equal(r.status, "invalid");
  assert.equal(calls.length, 0);
});

test("network failure reports unavailable and allows retry", async () => {
  const sent = new Set();
  const r = await submitSequence({ exercise: "squat", frames: frames33(), sequenceKey: "retry",
    sentKeys: sent, fetchImpl: async () => { throw new Error("network"); } });
  assert.equal(r.status, "unavailable");
  assert.equal(sent.has("retry"), false);
});

test("503 maps to unavailable, 400 to failed", async () => {
  const sent = new Set();
  const r1 = await submitSequence({ exercise: "squat", frames: frames33(), sequenceKey: "a", sentKeys: sent,
    fetchImpl: async () => ({ ok: false, status: 503 }) });
  assert.equal(r1.status, "unavailable");
  const r2 = await submitSequence({ exercise: "squat", frames: frames33(), sequenceKey: "b", sentKeys: sent,
    fetchImpl: async () => ({ ok: false, status: 400 }) });
  assert.equal(r2.status, "failed");
});

test("422 maps to failed and 502 to unavailable, never to a prediction", async () => {
  const sent = new Set();
  const r422 = await submitSequence({ exercise: "squat", frames: frames33(), sequenceKey: "e422", sentKeys: sent,
    fetchImpl: async () => ({ ok: false, status: 422 }) });
  assert.equal(r422.status, "failed");
  assert.equal(r422.result, undefined);

  const r502 = await submitSequence({ exercise: "squat", frames: frames33(), sequenceKey: "e502", sentKeys: sent,
    fetchImpl: async () => ({ ok: false, status: 502 }) });
  assert.equal(r502.status, "unavailable");
  assert.equal(r502.result, undefined);
});

test("uncertain band is only flagged between 0.4 and 0.6", async () => {
  const calls = [];
  const r = await submitSequence({ exercise: "squat", frames: frames33(), sequenceKey: "u", fetchImpl: okFetch(calls, { exercise: "squat", prediction: "correct", label: 1, probability_correct: 0.5 }) });
  assert.equal(r.result.uncertain, true);
  const r2 = await submitSequence({ exercise: "squat", frames: frames33(), sequenceKey: "u2", fetchImpl: okFetch(calls, { exercise: "squat", prediction: "correct", label: 1, probability_correct: 0.9 }) });
  assert.equal(r2.result.uncertain, false);
});

// ---------------------------------------------------------------- assessor
const fill = (a, n = SEQUENCE_FRAMES) => { for (let i = 0; i < n; i += 1) a.pushFrame(frame33(i)); };

test("assessor: incomplete sequence is not submitted", async () => {
  const calls = []; const states = [];
  const a = createSequenceAssessor({ exercise: "squat", fetchImpl: okFetch(calls), onState: (s) => states.push(s) });
  a.startSession(); fill(a, 5);
  const r = await a.completeRep(1);
  assert.equal(r.status, "invalid");
  assert.equal(calls.length, 0);
});

test("assessor: one submission per rep, prediction mapped to UI state", async () => {
  const calls = []; const states = [];
  const a = createSequenceAssessor({ exercise: "squat", fetchImpl: okFetch(calls), onState: (s) => states.push(s) });
  a.startSession(); fill(a);
  const r = await a.completeRep(1);
  assert.equal(r.status, "ok");
  assert.equal(calls.length, 1);
  assert.deepEqual(states.map((s) => s.status), ["ANALYZING", "FORM_ISSUE"]);
  const again = await a.completeRep(1);
  assert.equal(again.status, "duplicate");
  assert.equal(calls.length, 1);
});

test("assessor: stale response never overwrites newer state", async () => {
  const states = []; const resolvers = [];
  const deferred = () => new Promise((resolve) => resolvers.push(resolve));
  const a = createSequenceAssessor({ exercise: "squat", fetchImpl: deferred, onState: (s) => states.push(s) });
  a.startSession(); fill(a);
  const p1 = a.completeRep(1);
  fill(a);
  const p2 = a.completeRep(2);
  resolvers[1]({ ok: true, status: 200, json: async () => ({ exercise: "squat", prediction: "correct", label: 1, probability_correct: 0.9 }) });
  await p2;
  resolvers[0]({ ok: true, status: 200, json: async () => ({ exercise: "squat", prediction: "incorrect", label: 0, probability_correct: 0.1 }) });
  const r1 = await p1;
  assert.equal(r1.status, "stale");
  assert.equal(states[states.length - 1].status, "GOOD");
});

test("assessor: unavailable ML service maps to UNAVAILABLE", async () => {
  const states = [];
  const a = createSequenceAssessor({ exercise: "squat", onState: (s) => states.push(s),
    fetchImpl: async () => ({ ok: false, status: 503 }) });
  a.startSession(); fill(a);
  await a.completeRep(1);
  assert.equal(states[states.length - 1].status, "UNAVAILABLE");
});

test("assessor: push-up uses the MP33 buffer and endpoint", async () => {
  const calls = [];
  const states = [];
  const a = createSequenceAssessor({
    exercise: "pushup",
    fetchImpl: okFetch(calls, {
      exercise: "pushup", prediction: "incorrect", label: 0,
      probability_correct: 0.2, calibrated: false,
      input_schema: "mediapipe33_common13_xy_16frames", cross_domain: true,
    }),
    onState: (s) => states.push(s),
  });
  a.startSession(); fill(a);
  const r = await a.completeRep(1);
  assert.equal(r.status, "ok");
  assert.equal(calls[0].url, "/api/workout/predict_pushup_mp33_sequence");
  assert.deepEqual(states.map((s) => s.status), ["ANALYZING", "FORM_ISSUE"]);
});
