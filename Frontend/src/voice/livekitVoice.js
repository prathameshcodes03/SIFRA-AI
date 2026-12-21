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

/** Append a final transcription segment, bounded so a long session cannot grow forever. */
export function appendTranscriptEntry(entries, { identity, text }, limit = 50) {
  const clean = String(text || "").trim();
  if (!clean) return entries;
  const entry = {
    id: `${identity || "unknown"}-${entries.length}`,
    identity: identity || "unknown",
    isAgent: String(identity || "").startsWith("agent-"),
    text: clean,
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
