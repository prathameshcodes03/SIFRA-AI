/**
 * Pure helpers for the LiveKit voice coach UI.
 *
 * The Room itself is created in VoiceCoachLive; these functions are kept
 * separate so they can be unit-tested without a browser or a LiveKit server.
 */

export const VOICE_STATUS = Object.freeze({
  IDLE: "idle",
  REQUESTING_TOKEN: "requesting_token",
  CONNECTING: "connecting",
  CONNECTED: "connected",
  RECONNECTING: "reconnecting",
  DISCONNECTED: "disconnected",
  ERROR: "error",
});

export const AGENT_STATE = Object.freeze({
  LISTENING: "listening",
  THINKING: "thinking",
  SPEAKING: "speaking",
});

const CONTROL_ACTIONS = new Set(["pause", "resume", "end"]);

const ACTIVE_VOICE_STATUSES = new Set([
  VOICE_STATUS.REQUESTING_TOKEN,
  VOICE_STATUS.CONNECTING,
  VOICE_STATUS.CONNECTED,
  VOICE_STATUS.RECONNECTING,
]);

/** True only when a new voice session can safely start. */
export function canStartVoiceSession({ status, hasRoom = false, starting = false } = {}) {
  if (hasRoom || starting) return false;
  return !ACTIVE_VOICE_STATUSES.has(status);
}

/**
 * What automatic startup should do, given the saved preference and the
 * browser's microphone permission. It never connects when permission is
 * merely "prompt" - the user gets an explanation and an explicit button.
 */
export function autoStartDecision({
  enabled,
  permission,
  hasRoom = false,
  status = VOICE_STATUS.IDLE,
} = {}) {
  if (!enabled || hasRoom || !canStartVoiceSession({ status })) return "idle";
  if (permission === "granted") return "start";
  if (permission === "denied") return "blocked";
  if (permission === "prompt") return "explain";
  return "manual";
}

/** Parse an agent data-channel control message. Returns null for anything else. */
export function parseWorkoutControl(payload) {
  try {
    const bytes =
      payload instanceof Uint8Array ? payload : new Uint8Array(payload || []);
    const data = JSON.parse(new TextDecoder().decode(bytes));
    if (data?.type !== "workout_control") return null;
    if (!CONTROL_ACTIONS.has(data.action)) return null;
    return {
      action: data.action,
      reason: typeof data.reason === "string" ? data.reason : "",
    };
  } catch {
    return null;
  }
}

/** Reduce a workout control into the workout-screen state. */
export function applyWorkoutControl(state, control) {
  if (!control) return state;
  if (control.action === "pause") return { ...state, paused: true, ended: false };
  if (control.action === "resume") return { ...state, paused: false, ended: false };
  if (control.action === "end") return { ...state, paused: true, ended: true };
  return state;
}

/** Normalise the agent's `lk.agent.state` attribute. */
export function normalizeAgentState(value) {
  const state = String(value || "").toLowerCase();
  return [AGENT_STATE.LISTENING, AGENT_STATE.THINKING, AGENT_STATE.SPEAKING].includes(state)
    ? state
    : null;
}

/**
 * Upsert a transcription segment, bounded so a long session cannot grow forever.
 *
 * The agent emits interim updates and then a final event for the same
 * `lk.segment_id`. Keying by participant + segment replaces the partial text
 * with the final text and collapses duplicate finals, while a genuinely
 * repeated utterance has a new segment id and is preserved.
 */
export function appendTranscriptEntry(
  entries,
  { identity, text, final = true, segmentId = null, streamId = null },
  limit = 50
) {
  const clean = String(text || "").trim();
  if (!clean) return entries;
  const who = identity || "unknown";
  const key = segmentId
    ? `${who}:segment:${segmentId}`
    : `${who}:stream:${streamId || entries.length}`;

  const index = entries.findIndex((entry) => entry.key === key);
  if (index >= 0) {
    const existing = entries[index];
    if (existing.final && final && existing.text === clean) return entries;
    const next = entries.slice();
    next[index] = { ...existing, text: clean, final: Boolean(final) };
    return next;
  }

  const entry = {
    id: key,
    key,
    identity: who,
    isAgent: who.startsWith("agent-"),
    text: clean,
    final: Boolean(final),
  };
  return [...entries, entry].slice(-limit);
}

/** User-facing message for microphone, auth and network failures. */
export function describeVoiceError(error) {
  const name = error?.name || "";
  if (name === "NotAllowedError" || name === "PermissionDeniedError") {
    return "Microphone permission was denied. Allow microphone access to use the voice coach.";
  }
  if (name === "NotFoundError") return "No microphone was found on this device.";
  if (name === "NotReadableError") {
    return "The microphone is already in use by another application.";
  }
  const status = error?.response?.status;
  if (status === 401) return "Your session expired. Please log in again.";
  if (status === 429) return "Too many voice session requests. Wait a moment and try again.";
  if (status === 503) return "The voice service is not configured right now.";
  return "Could not start the voice coach. Please try again.";
}
