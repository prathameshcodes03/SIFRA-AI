import test from "node:test";
import assert from "node:assert/strict";

import {
  AGENT_STATE,
  VOICE_STATUS,
  appendTranscriptEntry,
  applyWorkoutControl,
  autoStartDecision,
  canStartVoiceSession,
  describeVoiceError,
  normalizeAgentState,
  parseWorkoutControl,
} from "../src/voice/livekitVoice.js";

const encode = (value) => new TextEncoder().encode(JSON.stringify(value));

test("parses valid workout control messages only", () => {
  assert.deepEqual(parseWorkoutControl(encode({ type: "workout_control", action: "pause" })), {
    action: "pause",
    reason: "",
  });
  assert.equal(parseWorkoutControl(encode({ type: "workout_control", action: "resume" })).action, "resume");
  assert.equal(parseWorkoutControl(encode({ type: "workout_control", action: "end", reason: "done" })).reason, "done");
  assert.equal(parseWorkoutControl(encode({ type: "other", action: "pause" })), null);
  assert.equal(parseWorkoutControl(encode({ type: "workout_control", action: "delete" })), null);
  assert.equal(parseWorkoutControl(new TextEncoder().encode("not json")), null);
  assert.equal(parseWorkoutControl(null), null);
});

test("workout controls pause, resume and end the frontend session", () => {
  let state = { paused: false, ended: false };
  state = applyWorkoutControl(state, { action: "pause" });
  assert.deepEqual(state, { paused: true, ended: false });
  state = applyWorkoutControl(state, { action: "resume" });
  assert.deepEqual(state, { paused: false, ended: false });
  state = applyWorkoutControl(state, { action: "end" });
  assert.deepEqual(state, { paused: true, ended: true });
});

test("agent state attribute is normalised", () => {
  assert.equal(normalizeAgentState("speaking"), AGENT_STATE.SPEAKING);
  assert.equal(normalizeAgentState("THINKING"), AGENT_STATE.THINKING);
  assert.equal(normalizeAgentState("sleeping"), null);
  assert.equal(normalizeAgentState(undefined), null);
});

test("transcript entries are labelled and bounded", () => {
  let entries = [];
  entries = appendTranscriptEntry(entries, { identity: "agent-AJ_1", text: "Hello" });
  entries = appendTranscriptEntry(entries, { identity: "user-1", text: "Hi" });
  entries = appendTranscriptEntry(entries, { identity: "user-1", text: "   " });
  assert.equal(entries.length, 2);
  assert.equal(entries[0].isAgent, true);
  assert.equal(entries[1].isAgent, false);

  for (let index = 0; index < 10; index += 1) {
    entries = appendTranscriptEntry(
      entries,
      { identity: "user-1", text: `line ${index}`, streamId: String(index) },
      3
    );
  }
  assert.equal(entries.length, 3);
});

test("partial transcripts are replaced by their final segment", () => {
  let entries = [];
  entries = appendTranscriptEntry(entries, {
    identity: "user-1", text: "Rig", final: false, segmentId: "seg-1",
  });
  entries = appendTranscriptEntry(entries, {
    identity: "user-1", text: "Right.", final: true, segmentId: "seg-1",
  });
  assert.equal(entries.length, 1);
  assert.equal(entries[0].text, "Right.");
  assert.equal(entries[0].final, true);

  // A duplicated final event for the same segment must not append again.
  entries = appendTranscriptEntry(entries, {
    identity: "user-1", text: "Right.", final: true, segmentId: "seg-1",
  });
  assert.equal(entries.length, 1);
});

test("legitimate repeated speech with new segment ids is preserved", () => {
  let entries = [];
  entries = appendTranscriptEntry(entries, {
    identity: "user-1", text: "Right.", final: true, segmentId: "seg-1",
  });
  entries = appendTranscriptEntry(entries, {
    identity: "user-1", text: "Right.", final: true, segmentId: "seg-2",
  });
  assert.equal(entries.length, 2);
  assert.deepEqual(entries.map((e) => e.text), ["Right.", "Right."]);
});

test("voice start is guarded against duplicate sessions", () => {
  assert.equal(canStartVoiceSession({ status: VOICE_STATUS.IDLE }), true);
  assert.equal(canStartVoiceSession({ status: VOICE_STATUS.DISCONNECTED }), true);
  assert.equal(canStartVoiceSession({ status: VOICE_STATUS.ERROR }), true);
  for (const status of [
    VOICE_STATUS.REQUESTING_TOKEN,
    VOICE_STATUS.CONNECTING,
    VOICE_STATUS.CONNECTED,
    VOICE_STATUS.RECONNECTING,
  ]) {
    assert.equal(canStartVoiceSession({ status }), false, status);
  }
  assert.equal(canStartVoiceSession({ status: VOICE_STATUS.IDLE, hasRoom: true }), false);
  assert.equal(canStartVoiceSession({ status: VOICE_STATUS.IDLE, starting: true }), false);
});

test("auto-start never bypasses permission", () => {
  assert.equal(autoStartDecision({ enabled: true, permission: "granted" }), "start");
  assert.equal(autoStartDecision({ enabled: true, permission: "prompt" }), "explain");
  assert.equal(autoStartDecision({ enabled: true, permission: "denied" }), "blocked");
  assert.equal(autoStartDecision({ enabled: true, permission: "unknown" }), "manual");
  assert.equal(autoStartDecision({ enabled: false, permission: "granted" }), "idle");
  assert.equal(autoStartDecision({ enabled: true, permission: "granted", hasRoom: true }), "idle");
  assert.equal(autoStartDecision({
    enabled: true, permission: "granted", status: VOICE_STATUS.CONNECTED,
  }), "idle");
});

test("voice errors become actionable messages", () => {
  assert.match(describeVoiceError({ name: "NotAllowedError" }), /Microphone permission/);
  assert.match(describeVoiceError({ name: "NotFoundError" }), /No microphone/);
  assert.match(describeVoiceError({ response: { status: 401 } }), /session expired/i);
  assert.match(describeVoiceError({ response: { status: 429 } }), /Too many/);
  assert.match(describeVoiceError(new Error("boom")), /Could not start/);
});
