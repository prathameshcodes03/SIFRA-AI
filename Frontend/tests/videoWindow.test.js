import test from "node:test";
import assert from "node:assert/strict";

import { createVideoWindow, DEFAULT_VIDEO_WINDOW } from "../src/exercises/videoWindow.js";

/**
 * Rolling capture window for the video models.
 * Pure logic: frames are opaque, time is injected.
 */

const fill = (win, count, startAt = 0, step = 1000) => {
  for (let i = 0; i < count; i += 1) win.maybeSample(`f${i}`, startAt + i * step);
};

test("samples at most one frame per interval", () => {
  const win = createVideoWindow();
  assert.equal(win.maybeSample("a", 0), true);
  assert.equal(win.maybeSample("b", 500), false);
  assert.equal(win.maybeSample("c", 1000), true);
  assert.deepEqual(win.snapshot(), ["a", "c"]);
});

test("keeps a rolling window of at most 32 frames", () => {
  const win = createVideoWindow();
  fill(win, 40);
  assert.equal(win.length, DEFAULT_VIDEO_WINDOW.maxFrames);
  assert.equal(win.snapshot()[0], "f8");
  assert.equal(win.snapshot().at(-1), "f39");
});

test("is not ready until the full 32-frame input exists", () => {
  const win = createVideoWindow();
  fill(win, 31);
  assert.equal(win.isReady(40000), false);
  win.maybeSample("f31", 31000);
  assert.equal(win.isReady(40000), true);
});

test("enforces the cooldown between submissions", () => {
  const win = createVideoWindow();
  fill(win, 32);
  win.markSubmitted(32000);
  win.markSettled();
  assert.equal(win.isReady(32000 + 1000), false);
  assert.equal(win.isReady(32000 + DEFAULT_VIDEO_WINDOW.cooldownMs), true);
});

test("blocks sampling and readiness while a request is pending", () => {
  const win = createVideoWindow();
  fill(win, 32);
  win.markSubmitted(16000);
  assert.equal(win.maybeSample("f16", 17000), false);
  assert.equal(win.isReady(30000), false);
  win.markSettled();
  assert.equal(win.isReady(30000), true);
  assert.equal(win.maybeSample("f17", 32000), true);
});

test("reset clears frames, cooldown and pending state", () => {
  const win = createVideoWindow();
  fill(win, 32);
  win.markSubmitted(16000);
  win.reset();
  assert.equal(win.length, 0);
  assert.equal(win.isPending, false);
  assert.equal(win.isReady(16000), false);
});

test("accepts custom options", () => {
  const win = createVideoWindow({ minFrames: 2, sampleIntervalMs: 100 });
  win.maybeSample("a", 0);
  win.maybeSample("b", 100);
  assert.equal(win.isReady(100), true);
});
