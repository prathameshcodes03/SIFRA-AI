/**
 * Voice preferences and browser permission helpers.
 *
 * The auto-start preference is stored locally (smallest mechanism that fits
 * the existing app - there is no server-side settings store). Automatic
 * connection still requires the browser's microphone permission and never
 * overrides an explicit opt-out.
 */

export const AUTO_START_KEY = "sifra.voice.autoStart";

export function readAutoStart(storage = globalThis.localStorage) {
  try {
    const value = storage?.getItem(AUTO_START_KEY);
    if (value === null || value === undefined) return true;
    return value === "true";
  } catch {
    return true;
  }
}

export function writeAutoStart(enabled, storage = globalThis.localStorage) {
  try {
    storage?.setItem(AUTO_START_KEY, enabled ? "true" : "false");
  } catch {
    // Private mode / blocked storage: the in-memory choice still works.
  }
}

export async function queryMicrophonePermission(permissions = globalThis.navigator?.permissions) {
  if (!permissions?.query) return "unknown";
  try {
    const status = await permissions.query({ name: "microphone" });
    return status?.state || "unknown";
  } catch {
    // Safari and some embedded browsers do not expose microphone permission.
    return "unknown";
  }
}
