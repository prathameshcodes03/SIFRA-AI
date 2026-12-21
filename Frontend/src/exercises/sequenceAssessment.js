/**
 * Sequence-based ML assessment client for the SIFRA workout loop.
 *
 * Collects a fixed-size window of MediaPipe-33 landmark frames and submits it
 * to the backend sequence endpoint at most once per completed repetition.
 *
 * Contract notes:
 *  - Squat: the trained XGBoost model consumes MediaPipe-33 sequences.
 *  - Push-up: the ORIGINAL model consumes the REHAB24-6 26-joint schema and is
 *    never fed MediaPipe data. The live camera uses a SEPARATE common-13 model
 *    trained from the genuine Push-up labels; it is served by its own endpoint
 *    and is explicitly cross-domain/uncalibrated.
 */

export const SEQUENCE_FRAMES = 16;
export const SQUAT_LANDMARKS = 33;
// Live MediaPipe input for the separate Push-up common-13 model.
export const PUSHUP_LANDMARKS = 33;
export const PUSHUP_REHAB_LANDMARKS = 26;
const SEQUENCE_LANDMARKS = { squat: SQUAT_LANDMARKS, pushup: PUSHUP_LANDMARKS };
const PUSHUP_MP33_ENDPOINT = "/api/workout/predict_pushup_mp33_sequence";
const SQUAT_ENDPOINT = "/api/workout/predict_sequence/squat";

/**
 * Ring buffer of the last `frames` landmark frames.
 * Each frame is an array of [x, y] or [x, y, z, visibility].
 */
export function createLandmarkBuffer({ frames = SEQUENCE_FRAMES, landmarks } = {}) {
  const capacity = frames;
  const expected = landmarks;
  let items = [];

  function push(frame) {
    if (!Array.isArray(frame)) return false;
    if (expected && frame.length !== expected) return false;
    const clean = frame.map((lm) => {
      if (!Array.isArray(lm) || lm.length < 2) return null;
      const pair = [Number(lm[0]), Number(lm[1])];
      return pair.every(Number.isFinite) ? pair : null;
    });
    if (clean.some((lm) => lm === null)) return false;
    items.push(clean);
    if (items.length > capacity) items = items.slice(items.length - capacity);
    return true;
  }

  return {
    push,
    get isFull() { return items.length === capacity; },
    get size() { return items.length; },
    snapshot() { return items.slice(); },
    reset() { items = []; },
  };
}

/**
 * Submit one completed repetition exactly once.
 *
 * @param {object} opts
 * @param {"squat"|"pushup"} opts.exercise
 * @param {Array} opts.frames        16 landmark frames
 * @param {string} opts.sequenceKey  unique id (participant/rep/view) for dedupe
 * @param {Function} opts.fetchImpl  fetch-compatible function
 * @param {string} [opts.apiBase]    backend base URL
 * @param {Set} [opts.sentKeys]      shared dedupe set across calls
 * @returns {Promise<{status: "ok"|"duplicate"|"invalid"|"blocked"|"unavailable"|"failed", result?: object, message?: string}>}
 */
export async function submitSequence({
  exercise, frames, sequenceKey, fetchImpl, apiBase = "", sentKeys = new Set(),
}) {
  const expected = SEQUENCE_LANDMARKS[exercise];
  if (!expected) {
    return { status: "invalid", message: `unsupported exercise for sequence assessment: ${exercise}` };
  }
  if (!Array.isArray(frames) || frames.length !== SEQUENCE_FRAMES ||
      frames.some((f) => !Array.isArray(f) || f.length !== expected)) {
    return { status: "invalid", message: `expected ${SEQUENCE_FRAMES} frames of ${expected} landmarks` };
  }
  if (!sequenceKey) return { status: "invalid", message: "sequenceKey is required" };
  if (sentKeys.has(sequenceKey)) return { status: "duplicate" };
  sentKeys.add(sequenceKey);

  const endpoint = exercise === "pushup" ? PUSHUP_MP33_ENDPOINT : SQUAT_ENDPOINT;
  let response;
  try {
    response = await fetchImpl(`${apiBase}${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ frames }),
    });
  } catch {
    sentKeys.delete(sequenceKey);  // allow a retry after a network failure
    return { status: "unavailable", message: "ML assessment service is unreachable." };
  }
  if (!response.ok) {
    sentKeys.delete(sequenceKey);
    if (response.status >= 500) return { status: "unavailable", message: "ML assessment service is unavailable." };
    return { status: "failed", message: `request rejected (${response.status})` };
  }
  let body = null;
  try { body = await response.json(); } catch { /* fallthrough */ }
  if (!body || typeof body.prediction !== "string") {
    sentKeys.delete(sequenceKey);
    return { status: "failed", message: "invalid response from ML assessment service." };
  }
  const probability = typeof body.probability_correct === "number" ? body.probability_correct : null;
  const uncertain = probability !== null && probability > 0.4 && probability < 0.6;
  return {
    status: "ok",
    result: {
      exercise: body.exercise,
      prediction: body.prediction,
      label: body.label,
      probabilityCorrect: probability,
      calibrated: body.calibrated === true,
      crossDomain: body.cross_domain === true,
      inputSchema: body.input_schema ?? null,
      uncertain,  // display band only; NOT a validated threshold
      model: body.model ?? null,
    },
  };
}

/**
 * Stateful controller for one workout session: rolling buffer, one submission
 * per completed repetition, stale-response guard and UI state transitions.
 *
 * @param {object} opts
 * @param {"squat"|"pushup"} opts.exercise
 * @param {Function} opts.fetchImpl
 * @param {string} [opts.apiBase]
 * @param {Function} [opts.onState] receives {status, rep, result, message}
 *        status: ANALYZING | GOOD | FORM_ISSUE | UNCERTAIN | ERROR | UNAVAILABLE
 */
export function createSequenceAssessor({
  exercise, fetchImpl, apiBase = "", onState = () => {}, frames = SEQUENCE_FRAMES,
  landmarks = SEQUENCE_LANDMARKS[exercise] ?? 33,
}) {
  const buffer = createLandmarkBuffer({ frames, landmarks });
  const sent = new Set();
  let session = 0;
  let latestRequest = 0;
  let latestRep = null;

  return {
    get bufferFull() { return buffer.isFull; },
    get bufferSize() { return buffer.size; },
    startSession() { session += 1; buffer.reset(); latestRep = null; },
    pushFrame(frame) { return buffer.push(frame); },
    async completeRep(repNumber) {
      if (repNumber === latestRep) return { status: "duplicate" };
      if (!buffer.isFull) return { status: "invalid", message: "sequence incomplete" };
      latestRep = repNumber;
      const sequence = buffer.snapshot();
      buffer.reset();
      const requestId = latestRequest += 1;
      const sequenceKey = `${session}_rep${repNumber}`;
      onState({ status: "ANALYZING", rep: repNumber });
      const res = await submitSequence({ exercise, frames: sequence, sequenceKey,
        fetchImpl, apiBase, sentKeys: sent });
      if (requestId !== latestRequest) return { status: "stale" };
      if (res.status === "ok") {
        const status = res.result.uncertain ? "UNCERTAIN"
          : (res.result.prediction === "correct" ? "GOOD" : "FORM_ISSUE");
        onState({ status, rep: repNumber, result: res.result });
      } else if (res.status === "duplicate") {
        // already reported; nothing to update
      } else if (res.status === "unavailable") {
        onState({ status: "UNAVAILABLE", rep: repNumber, message: res.message });
      } else {
        onState({ status: "ERROR", rep: repNumber, message: res.message });
      }
      return res;
    },
  };
}
