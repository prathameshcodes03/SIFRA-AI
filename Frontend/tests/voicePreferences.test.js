import test from "node:test";
import assert from "node:assert/strict";

import {
  AUTO_START_KEY,
  queryMicrophonePermission,
  readAutoStart,
  writeAutoStart,
} from "../src/voice/voicePreferences.js";

const memoryStorage = () => {
  const data = new Map();
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
  };
};

test("auto-start defaults on and respects an explicit opt-out", () => {
  const storage = memoryStorage();
  assert.equal(readAutoStart(storage), true);
  writeAutoStart(false, storage);
  assert.equal(storage.getItem(AUTO_START_KEY), "false");
  assert.equal(readAutoStart(storage), false);
  writeAutoStart(true, storage);
  assert.equal(readAutoStart(storage), true);
});

test("blocked storage falls back to the in-memory default without throwing", () => {
  const blocked = {
    getItem() { throw new Error("blocked"); },
    setItem() { throw new Error("blocked"); },
  };
  assert.equal(readAutoStart(blocked), true);
  assert.doesNotThrow(() => writeAutoStart(false, blocked));
});

test("microphone permission is queried without prompting", async () => {
  const make = (state) => ({
    query: async () => ({ state }),
  });
  assert.equal(await queryMicrophonePermission(make("granted")), "granted");
  assert.equal(await queryMicrophonePermission(make("prompt")), "prompt");
  assert.equal(await queryMicrophonePermission(make("denied")), "denied");
  assert.equal(await queryMicrophonePermission({
    query: async () => { throw new Error("unsupported"); },
  }), "unknown");
  assert.equal(await queryMicrophonePermission(undefined), "unknown");
});
