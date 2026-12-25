require("dotenv").config();

const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const crypto = require("node:crypto");
const jwt = require("jsonwebtoken");
const bcrypt = require("bcrypt");

process.env.LIVEKIT_URL = "wss://livekit.test.local";
process.env.LIVEKIT_API_KEY = "test-livekit-key";
process.env.LIVEKIT_API_SECRET = "test-livekit-secret-value";
process.env.LIVEKIT_AGENT_NAME = "sifra-voice-coach";

const app = require("../src/app.js");
const { prisma } = require("../src/data/db.js");

/**
 * End-to-end JWT behaviour with fake users and the test JWT_SECRET:
 * registration/login issuance, verification failures, the three token
 * systems (app JWT, LiveKit participant token, scoped agent JWT) and
 * their non-interchangeability. No real credentials or production
 * requests are involved.
 */

let server;
let basePort;
let user;
let otherUser;
let appToken;
let agentToken;
let ownedWorkout;

const PASSWORD = "password123";

const request = (method, path, { body, bearer, cookie, rawHeaders } = {}) =>
  new Promise((resolve, reject) => {
    const payload = body === undefined ? null : JSON.stringify(body);
    const headers = { Origin: "http://localhost:5173", ...(rawHeaders || {}) };
    if (cookie) headers.Cookie = `token=${cookie}`;
    if (bearer) headers.Authorization = `Bearer ${bearer}`;
    if (payload) {
      headers["Content-Type"] = "application/json";
      headers["Content-Length"] = Buffer.byteLength(payload);
    }
    const req = http.request({ port: basePort, path, method, headers }, (res) => {
      let data = "";
      res.on("data", (chunk) => (data += chunk));
      res.on("end", () => {
        let parsed = null;
        try {
          parsed = JSON.parse(data);
        } catch {
          parsed = null;
        }
        resolve({ status: res.statusCode, body: parsed, headers: res.headers });
      });
    });
    req.on("error", reject);
    if (payload) req.write(payload);
    req.end();
  });

const tokenCookie = (res) => {
  const set = res.headers["set-cookie"] || [];
  const found = set.find((c) => c.startsWith("token="));
  if (!found) return null;
  return { raw: found, value: found.split(";")[0].slice("token=".length) };
};

test.before(async () => {
  server = app.listen(0);
  await new Promise((resolve) => server.once("listening", resolve));
  basePort = server.address().port;
  const stamp = Date.now();

  user = await prisma.user.create({
    data: {
      fullName: "Jwt Auth User",
      email: `jwt-auth-${stamp}@test.local`,
      password: await bcrypt.hash(PASSWORD, 10),
      age: 28,
      gender: "OTHER",
      weight: 75,
      tokenVersion: 0,
    },
  });
  otherUser = await prisma.user.create({
    data: {
      fullName: "Jwt Other User",
      email: `jwt-other-${stamp}@test.local`,
      password: "not-a-real-hash",
      age: 31,
      gender: "OTHER",
      weight: 80,
    },
  });
  ownedWorkout = await prisma.workout.create({
    data: { exercise: "Squat", sets: 3, reps: 10, completed: false, userId: user.id },
  });
  appToken = jwt.sign(
    { id: user.id, email: user.email, tv: 0 },
    process.env.JWT_SECRET,
    { expiresIn: "1h" },
  );
  agentToken = jwt.sign(
    { id: user.id, tv: 0, scope: "voice_agent" },
    process.env.JWT_SECRET,
    { expiresIn: "15m" },
  );
});

test.after(async () => {
  await prisma.workout.delete({ where: { id: ownedWorkout.id } }).catch(() => {});
  await prisma.user.delete({ where: { id: user.id } }).catch(() => {});
  await prisma.user.delete({ where: { id: otherUser.id } }).catch(() => {});
  server.close();
});

test("registration issues a valid app JWT cookie for the new user", async () => {
  const stamp = Date.now();
  const email = `jwt-register-${stamp}@test.local`;
  const otp = "246810";
  // Mirror otp.service hashing: HMAC-SHA256 keyed by JWT_SECRET (no OTP_SECRET in test env).
  const hashedOtp = crypto
    .createHmac("sha256", process.env.JWT_SECRET)
    .update(otp)
    .digest("hex");
  await prisma.otpCode.create({
    data: {
      email,
      hashedOtp,
      expiresAt: new Date(Date.now() + 10 * 60 * 1000),
      lastSentAt: new Date(),
      attempts: 0,
      consumed: false,
    },
  });

  try {
    const res = await request("POST", "/api/auth/register", {
      body: {
        fullName: "Jwt Register User",
        email,
        password: PASSWORD,
        age: 27,
        gender: "MALE",
        weight: 70,
        otp,
      },
    });
    assert.equal(res.status, 201, JSON.stringify(res.body));
    assert.equal(res.body.success, true);

    const cookie = tokenCookie(res);
    assert.ok(cookie, "registration must set the auth cookie");
    assert.ok(cookie.raw.toLowerCase().includes("httponly"));

    const payload = jwt.verify(cookie.value, process.env.JWT_SECRET);
    assert.equal(payload.id, res.body.user.id);
    assert.equal(payload.email, email);
    assert.equal(payload.scope, undefined);
    assert.ok(payload.exp - payload.iat === 7 * 24 * 3600);

    const me = await request("GET", "/api/auth/me", { cookie: cookie.value });
    assert.equal(me.status, 200);
    assert.equal(me.body.user.email, email);
  } finally {
    await prisma.user.deleteMany({ where: { email } }).catch(() => {});
    await prisma.otpCode.deleteMany({ where: { email } }).catch(() => {});
  }
});

test("login issues a verifiable 7-day JWT with the correct user id", async () => {
  const res = await request("POST", "/api/auth/login", {
    body: { email: user.email, password: PASSWORD },
  });
  assert.equal(res.status, 200, JSON.stringify(res.body));
  assert.equal(res.body.user.id, user.id);
  assert.equal(res.body.user.password, undefined);

  const cookie = tokenCookie(res);
  assert.ok(cookie, "login must set the auth cookie");
  assert.match(cookie.raw.toLowerCase(), /httponly/);

  const payload = jwt.verify(cookie.value, process.env.JWT_SECRET);
  assert.equal(payload.id, user.id);
  assert.equal(payload.tv, user.tokenVersion ?? 0);
  assert.equal(payload.scope, undefined);
  assert.ok(payload.exp - payload.iat === 7 * 24 * 3600);
});

test("invalid credentials never generate a token", async () => {
  const wrongPassword = await request("POST", "/api/auth/login", {
    body: { email: user.email, password: "definitely-wrong" },
  });
  assert.equal(wrongPassword.status, 401);
  assert.equal(tokenCookie(wrongPassword), null);

  const unknownUser = await request("POST", "/api/auth/login", {
    body: { email: `jwt-nobody-${Date.now()}@test.local`, password: PASSWORD },
  });
  assert.equal(unknownUser.status, 401);
  assert.equal(tokenCookie(unknownUser), null);
});

test("missing signing secret fails closed: no token issued, verification rejected", async () => {
  const secret = process.env.JWT_SECRET;
  delete process.env.JWT_SECRET;
  try {
    const res = await request("POST", "/api/auth/login", {
      body: { email: user.email, password: PASSWORD },
    });
    assert.notEqual(res.status, 200);
    assert.equal(tokenCookie(res), null);

    const me = await request("GET", "/api/auth/me", { cookie: appToken });
    assert.equal(me.status, 401);
  } finally {
    process.env.JWT_SECRET = secret;
  }
});

test("expired, wrongly-signed and alg-none tokens are rejected", async () => {
  const expired = jwt.sign(
    { id: user.id, email: user.email, tv: 0 },
    process.env.JWT_SECRET,
    { expiresIn: -10 },
  );
  assert.equal((await request("GET", "/api/auth/me", { cookie: expired })).status, 401);

  const wrongSecret = jwt.sign(
    { id: user.id, email: user.email, tv: 0 },
    "some-other-secret",
    { expiresIn: "1h" },
  );
  assert.equal((await request("GET", "/api/auth/me", { bearer: wrongSecret })).status, 401);

  const algNone =
    `${Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url")}.` +
    `${Buffer.from(JSON.stringify({ id: user.id, tv: 0 })).toString("base64url")}.`;
  assert.equal((await request("GET", "/api/auth/me", { bearer: algNone })).status, 401);
});

test("missing or malformed Authorization returns 401", async () => {
  assert.equal((await request("GET", "/api/auth/me")).status, 401);
  assert.equal(
    (await request("GET", "/api/auth/me", { bearer: "not-a-jwt" })).status,
    401,
  );
  assert.equal(
    (await request("GET", "/api/auth/me", { rawHeaders: { Authorization: "Bearer" } })).status,
    401,
  );
  assert.equal(
    (await request("GET", "/api/auth/me", { rawHeaders: { Authorization: "Token abc" } })).status,
    401,
  );
});

test("valid app JWT accesses protected routes via cookie and via Bearer", async () => {
  const viaCookie = await request("GET", "/api/auth/me", { cookie: appToken });
  assert.equal(viaCookie.status, 200);
  assert.equal(viaCookie.body.user.id, user.id);

  const viaBearer = await request("GET", "/api/auth/me", { bearer: appToken });
  assert.equal(viaBearer.status, 200);
  assert.equal(viaBearer.body.user.id, user.id);
});

test("logout clears the auth cookie", async () => {
  const res = await request("POST", "/api/auth/logout", { cookie: appToken });
  assert.equal(res.status, 200);
  const cookie = tokenCookie(res);
  assert.ok(cookie, "logout must send a clearing Set-Cookie");
  assert.match(cookie.raw, /Max-Age=0|Expires=Thu, 01 Jan 1970/i);
});

test("LiveKit token endpoint rejects unauthenticated requests", async () => {
  const res = await request("POST", "/api/voice/token", { body: {} });
  assert.equal(res.status, 401);

  const forged = jwt.sign(
    { id: user.id, tv: 0 },
    "some-other-secret",
    { expiresIn: "1h" },
  );
  assert.equal(
    (await request("POST", "/api/voice/token", { bearer: forged, body: {} })).status,
    401,
  );
});

test("scoped agent JWT is read-only for the owner's workouts only", async () => {
  const list = await request("GET", "/api/workouts", { bearer: agentToken });
  assert.equal(list.status, 200);

  const own = await request("GET", `/api/workouts/${ownedWorkout.id}`, {
    bearer: agentToken,
  });
  assert.equal(own.status, 200);

  const create = await request("POST", "/api/workouts", {
    bearer: agentToken,
    body: { exercise: "Squat", sets: 1, reps: 1 },
  });
  assert.equal(create.status, 403);

  const me = await request("GET", "/api/auth/me", { bearer: agentToken });
  assert.equal(me.status, 403);

  const profile = await request("GET", "/api/profile", { bearer: agentToken });
  assert.equal(profile.status, 403);

  const voice = await request("POST", "/api/voice/token", {
    bearer: agentToken,
    body: {},
  });
  assert.equal(voice.status, 403);
});

test("the three token systems cannot be interchanged", async () => {
  const voice = await request("POST", "/api/voice/token", {
    cookie: appToken,
    body: {},
  });
  assert.equal(voice.status, 200, JSON.stringify(voice.body));
  const livekitToken = voice.body.token;
  assert.ok(livekitToken);

  // The LiveKit participant token is not an application JWT.
  assert.equal(
    (await request("GET", "/api/auth/me", { bearer: livekitToken })).status,
    401,
  );

  // The application JWT is not a valid LiveKit token (different secret).
  assert.throws(() => jwt.verify(appToken, process.env.LIVEKIT_API_SECRET));
  assert.throws(() => jwt.verify(livekitToken, process.env.JWT_SECRET));

  // The LiveKit token's `sub`-based payload carries no app `id` claim.
  const livekitPayload = jwt.decode(livekitToken);
  assert.equal(livekitPayload.id, undefined);
  assert.ok(livekitPayload.sub);

  // The agent JWT cannot act as the user's app JWT (no session/profile access).
  assert.equal(
    (await request("GET", "/api/auth/me", { bearer: agentToken })).status,
    403,
  );
});
