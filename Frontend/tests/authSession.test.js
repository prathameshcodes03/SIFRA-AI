import assert from "node:assert/strict";
import test from "node:test";

import { isSessionProbeRequest } from "../src/api/axios.js";

/**
 * The global 401 interceptor must not redirect for the session probe or
 * the login attempt themselves: a logged-out visitor opening a public
 * page gets an expected 401 from /api/auth/me and must stay put.
 */
test("session probe and login urls are recognised", () => {
  assert.equal(isSessionProbeRequest("/api/auth/me"), true);
  assert.equal(isSessionProbeRequest("/api/auth/login"), true);
  assert.equal(isSessionProbeRequest("/api/auth/me/"), true);
  assert.equal(isSessionProbeRequest("/api/auth/me?x=1"), true);
  assert.equal(
    isSessionProbeRequest("https://sifra-ai.onrender.com/api/auth/me"),
    true,
  );
  assert.equal(
    isSessionProbeRequest("https://sifra-ai.onrender.com/api/auth/login"),
    true,
  );
});

test("ordinary api urls are not session probes", () => {
  assert.equal(isSessionProbeRequest("/api/workouts"), false);
  assert.equal(isSessionProbeRequest("/api/workouts/stats"), false);
  assert.equal(isSessionProbeRequest("/api/auth/logout"), false);
  assert.equal(isSessionProbeRequest("/api/voice/token"), false);
  assert.equal(isSessionProbeRequest("/api/auth/members"), false);
});

test("missing url is not a session probe", () => {
  assert.equal(isSessionProbeRequest(undefined), false);
  assert.equal(isSessionProbeRequest(null), false);
  assert.equal(isSessionProbeRequest(""), false);
});
