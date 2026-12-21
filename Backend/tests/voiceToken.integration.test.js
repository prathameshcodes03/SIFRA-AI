const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const jwt = require("jsonwebtoken");

process.env.LIVEKIT_URL = "wss://livekit.test.local";
process.env.LIVEKIT_API_KEY = "test-livekit-key";
process.env.LIVEKIT_API_SECRET = "test-livekit-secret-value";
process.env.LIVEKIT_AGENT_NAME = "sifra-voice-coach";

const app = require("../src/app.js");
const { prisma } = require("../src/data/db.js");

/**
 * Real integration: authenticated user -> /api/voice/token -> LiveKit token
 * whose dispatch metadata carries a scoped SIFRA agent JWT -> that JWT reads
 * the user's own workout over the Express API as a Bearer token.
 *
 * No LiveKit server is contacted: token creation is local signing.
 */

let server;
let basePort;
let user;
let otherUser;
let ownedWorkout;
let foreignWorkout;
let userToken;
let agentToken;

const request = (method, path, { body, bearer, cookie } = {}) =>
  new Promise((resolve, reject) => {
    const payload = body === undefined ? null : JSON.stringify(body);
    const headers = { Origin: "http://localhost:5173" };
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
        resolve({ status: res.statusCode, body: parsed, raw: data });
      });
    });
    req.on("error", reject);
    if (payload) req.write(payload);
    req.end();
  });

test.before(async () => {
  server = app.listen(0);
  await new Promise((resolve) => server.once("listening", resolve));
  basePort = server.address().port;
  const stamp = Date.now();

  user = await prisma.user.create({
    data: {
      fullName: "Voice Integration User",
      email: `voice-int-${stamp}@test.local`,
      password: "not-a-real-hash",
      age: 30,
      gender: "OTHER",
      weight: 72,
    },
  });
  otherUser = await prisma.user.create({
    data: {
      fullName: "Other Voice User",
      email: `voice-other-${stamp}@test.local`,
      password: "not-a-real-hash",
      age: 31,
      gender: "OTHER",
      weight: 80,
    },
  });
  ownedWorkout = await prisma.workout.create({
    data: { exercise: "Squat", sets: 3, reps: 10, completed: false, userId: user.id },
  });
  foreignWorkout = await prisma.workout.create({
    data: { exercise: "Push-up", sets: 3, reps: 8, completed: false, userId: otherUser.id },
  });
  userToken = jwt.sign(
    { id: user.id, email: user.email, tv: user.tokenVersion ?? 0 },
    process.env.JWT_SECRET,
    { expiresIn: "1h" },
  );
  agentToken = jwt.sign(
    { id: user.id, tv: user.tokenVersion ?? 0, scope: "voice_agent" },
    process.env.JWT_SECRET,
    { expiresIn: "15m" },
  );
});

test.after(async () => {
  await prisma.user.delete({ where: { id: user.id } }).catch(() => {});
  await prisma.user.delete({ where: { id: otherUser.id } }).catch(() => {});
  server.close();
});

test("voice token carries scoped agent access and never leaks secrets", async () => {
  const res = await request("POST", "/api/voice/token", {
    cookie: userToken,
    body: { workoutId: ownedWorkout.id },
  });
  assert.equal(res.status, 200, JSON.stringify(res.body));
  assert.equal(res.body.success, true);
  assert.ok(res.body.token);
  assert.equal(res.body.url, "wss://livekit.test.local");
  assert.equal(res.body.workoutId, ownedWorkout.id);

  assert.equal(res.raw.includes("test-livekit-secret-value"), false);
  assert.equal(res.raw.includes(process.env.JWT_SECRET), false);

  const payload = jwt.decode(res.body.token);
  assert.equal(payload.video.room, res.body.roomName);
  assert.equal(payload.video.roomJoin, true);
  assert.equal(payload.video.roomAdmin, undefined);

  const dispatch = payload.roomConfig.agents[0];
  assert.equal(dispatch.agentName, "sifra-voice-coach");
  const metadata = JSON.parse(dispatch.metadata);
  assert.equal(metadata.user_id, user.id);
  assert.equal(metadata.workout_id, ownedWorkout.id);
  assert.equal(metadata.first_name, "Voice");
  assert.equal(metadata.email, undefined);

  const agentPayload = jwt.decode(metadata.agent_token);
  assert.equal(agentPayload.id, user.id);
  assert.equal(agentPayload.scope, "voice_agent");

  // The agent JWT is a real Bearer credential for this user's own data.
  const workoutRes = await request("GET", `/api/workouts/${ownedWorkout.id}`, {
    bearer: metadata.agent_token,
  });
  assert.equal(workoutRes.status, 200);
  assert.equal(workoutRes.body.workout.id, ownedWorkout.id);
});

test("agent Bearer token cannot read another user's workout", async () => {
  const res = await request("GET", `/api/workouts/${foreignWorkout.id}`, {
    bearer: userToken,
  });
  assert.equal(res.status, 403);
});

test("agent token is read-only and cannot mutate workouts", async () => {
  const res = await request("POST", "/api/workouts", {
    bearer: agentToken,
    body: { exercise: "Squat", sets: 1, reps: 1 },
  });
  assert.equal(res.status, 403);
  assert.match(res.body.message, /read-only workout access/);
});

test("agent token cannot reach profile or auth routes", async () => {
  const res = await request("GET", "/api/auth/me", { bearer: agentToken });
  assert.equal(res.status, 403);

  const profile = await request("GET", "/api/profile", { bearer: agentToken });
  assert.equal(profile.status, 403);
});

test("token endpoint refuses a workout that belongs to another user", async () => {
  const res = await request("POST", "/api/voice/token", {
    cookie: userToken,
    body: { workoutId: foreignWorkout.id },
  });
  assert.equal(res.status, 404);
  assert.equal(res.body.success, false);
});

test("unknown workout id is a clean 404", async () => {
  const res = await request("GET", "/api/workouts/00000000-0000-0000-0000-000000000000", {
    bearer: userToken,
  });
  assert.equal(res.status, 404);
});
