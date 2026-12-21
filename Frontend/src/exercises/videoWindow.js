/**
 * Rolling capture window for video-model assessment.
 *
 * The frozen models were trained on 32-frame clips sampled across a whole
 * exercise video (roughly one frame per second for 30 s clips). The window
 * therefore keeps at most 32 frames sampled at a fixed interval, and only
 * submits when it has enough temporal context and the cooldown has elapsed.
 *
 * Pure logic: frames are opaque values, time is injected, so it is testable
 * without a camera.
 */
export const DEFAULT_VIDEO_WINDOW = {
  sampleIntervalMs: 1000,
  maxFrames: 32,
  // The inference contract is exactly 32 frames (the training input), so a
  // partial window must never be submitted.
  minFrames: 32,
  cooldownMs: 8000,
};

export function createVideoWindow(options = {}) {
  const config = { ...DEFAULT_VIDEO_WINDOW, ...options };
  let frames = [];
  let lastSampleAt = -Infinity;
  let lastSubmitAt = -Infinity;
  let pending = false;

  return {
    /** Adds a frame if the sampling interval elapsed. Returns true if stored. */
    maybeSample(frame, now) {
      if (pending) return false;
      if (now - lastSampleAt < config.sampleIntervalMs) return false;
      lastSampleAt = now;
      frames.push(frame);
      if (frames.length > config.maxFrames) frames.shift();
      return true;
    },

    /** Whether a submission is allowed right now. */
    isReady(now) {
      return !pending && frames.length >= config.minFrames && now - lastSubmitAt >= config.cooldownMs;
    },

    /** Copy of the current window, oldest frame first. */
    snapshot() {
      return frames.slice();
    },

    markSubmitted(now) {
      pending = true;
      lastSubmitAt = now;
    },

    markSettled() {
      pending = false;
    },

    reset() {
      frames = [];
      lastSampleAt = -Infinity;
      lastSubmitAt = -Infinity;
      pending = false;
    },

    get length() {
      return frames.length;
    },

    get isPending() {
      return pending;
    },

    get config() {
      return { ...config };
    },
  };
}
