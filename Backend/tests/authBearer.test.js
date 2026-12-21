const test = require("node:test");
const assert = require("node:assert/strict");

const { extractAuthToken } = require("../src/Middlewares/auth.middleware.js");

test("cookie token is used for browser requests", () => {
  assert.equal(
    extractAuthToken({ cookies: { token: "cookie-token" }, headers: {} }),
    "cookie-token",
  );
});

test("Bearer token is used for server-to-server requests", () => {
  assert.equal(
    extractAuthToken({
      cookies: {},
      headers: { authorization: "Bearer agent-token" },
    }),
    "agent-token",
  );
});

test("cookie wins when both are present", () => {
  assert.equal(
    extractAuthToken({
      cookies: { token: "cookie-token" },
      headers: { authorization: "Bearer agent-token" },
    }),
    "cookie-token",
  );
});

test("missing or malformed authorization yields null", () => {
  assert.equal(extractAuthToken({ cookies: {}, headers: {} }), null);
  assert.equal(
    extractAuthToken({ cookies: {}, headers: { authorization: "Basic abc" } }),
    null,
  );
  assert.equal(
    extractAuthToken({ cookies: {}, headers: { authorization: "Bearer   " } }),
    null,
  );
});
