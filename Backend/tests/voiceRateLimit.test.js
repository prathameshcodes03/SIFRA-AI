const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const jwt = require("jsonwebtoken");

const app = require("../src/app.js");
const { prisma } = require("../src/data/db.js");

/**
 * The ElevenLabs coaching proxy must be authenticated: an anonymous caller
 * must never be able to spend the account's credits. Requests here use an
 * empty body so the handler stops at validation and never reaches ElevenLabs.
 */

let server;
let basePort;
let user;
let token;

test.before(async () => {
  server = app.listen(0);
  await new Promise((resolve) => server.once("listening", resolve));
  basePort = server.address().port;

  user = await prisma.user.create({
    data: {
      fullName: "Voice Rate Limit Test",
      email: `voice-rate-${Date.now()}@test.local`,
      password: "not-a-real-hash",
      age: 25,
      gender: "OTHER",
      weight: 70,
    },
  });
  token = jwt.sign(
    { id: user.id, email: user.email, tv: user.tokenVersion ?? 0 },
    process.env.JWT_SECRET,
    { expiresIn: "1h" },
  );
});

test.after(async () => {
  await prisma.user.delete({ where: { id: user.id } }).catch(() => {});
  server.close();
});

const postVoice = (body, { authenticated = true } = {}) =>
  new Promise((resolve, reject) => {
    const payload = JSON.stringify(body || {});
    const headers = {
      "Content-Type": "application/json",
      "Content-Length": Buffer.byteLength(payload),
      Origin: "http://localhost:5173",
    };
    if (authenticated) headers.Cookie = `token=${token}`;

    const req = http.request(
      { port: basePort, path: "/api/voice/coaching", method: "POST", headers },
      (res) => {
        let data = "";
        res.on("data", (chunk) => (data += chunk));
        res.on("end", () => {
          let parsed = null;
          try {
            parsed = JSON.parse(data);
          } catch {
            parsed = null;
          }
          resolve({ status: res.statusCode, body: parsed });
        });
      },
    );
    req.on("error", reject);
    req.end(payload);
  });

test("voice coaching rejects anonymous callers with 401", async () => {
  const res = await postVoice({ text: "hello" }, { authenticated: false });
  assert.equal(res.status, 401);
});

test("voice coaching rejects missing text with 400 (below rate limit)", async () => {
  const res = await postVoice({});
  assert.equal(res.status, 400);
  assert.equal(res.body.success, false);
  assert.equal(res.body.message, "Text is required");
});

test("voice coaching rate limit: repeated requests eventually receive 429", async () => {
  let status429At = null;
  const maxAttempts = 25;

  for (let i = 0; i < maxAttempts; i += 1) {
    const res = await postVoice({});
    if (res.status === 429) {
      status429At = i + 1;
      break;
    }
  }

  assert.ok(status429At, `Expected 429 within ${maxAttempts} requests`);
  assert.ok(
    status429At >= 16 && status429At <= 22,
    `Expected 429 around request 20, got ${status429At}`,
  );
});

test("voice coaching rate limit response has correct error shape", async () => {
  let exhausted = false;
  for (let i = 0; i < 25 && !exhausted; i += 1) {
    const res = await postVoice({});
    if (res.status === 429) {
      exhausted = true;
      assert.equal(res.body.success, false);
      assert.equal(
        res.body.message,
        "Too many voice coaching requests. Please try again later.",
      );
    }
  }
  assert.ok(exhausted, "Expected to exhaust the rate limit within 25 requests");
});
