const test = require("node:test");
const assert = require("node:assert/strict");
const jwt = require("jsonwebtoken");

process.env.LIVEKIT_URL = "wss://livekit.example.test";
process.env.LIVEKIT_API_KEY = "test-api-key";
process.env.LIVEKIT_API_SECRET = "test-api-secret-value";
process.env.LIVEKIT_AGENT_NAME = "sifra-voice-coach";
process.env.JWT_SECRET = "test-jwt-secret-value";

const {
  LiveKitConfigError,
  AGENT_TOKEN_TTL_SECONDS,
  PARTICIPANT_TOKEN_TTL_SECONDS,
  createVoiceSession,
  createRoomName,
  firstNameOnly,
} = require("../src/Services/livekitToken.service.js");

const USER = { id: "user-1", fullName: "Test User", tokenVersion: 3 };

test("voice session token has scoped LiveKit grants and no admin rights", () => {
  const session = createVoiceSession({ user: USER, workoutId: "workout-1" });
  const payload = jwt.decode(session.token);

  assert.equal(payload.iss, "test-api-key");
  assert.equal(payload.video.roomJoin, true);
  assert.equal(payload.video.room, session.roomName);
  assert.equal(payload.video.canPublish, true);
  assert.equal(payload.video.canSubscribe, true);
  assert.equal(payload.video.canPublishData, true);
  assert.equal(payload.video.roomAdmin, undefined);
  assert.equal(payload.video.roomCreate, undefined);
  assert.equal(payload.video.roomList, undefined);

  assert.equal(payload.exp - payload.nbf, PARTICIPANT_TOKEN_TTL_SECONDS);
  assert.ok(payload.sub.startsWith("user-user-1-"));
});

test("agent dispatch metadata carries the user scope and short-lived agent token", () => {
  const session = createVoiceSession({ user: USER, workoutId: "workout-1" });
  const payload = jwt.decode(session.token);
  const dispatch = payload.roomConfig.agents[0];

  assert.equal(dispatch.agentName, "sifra-voice-coach");
  const metadata = JSON.parse(dispatch.metadata);
  assert.equal(metadata.user_id, "user-1");
  assert.equal(metadata.workout_id, "workout-1");
  assert.equal(metadata.first_name, "Test");
  assert.equal(metadata.email, undefined);

  const agentPayload = jwt.decode(metadata.agent_token);
  assert.equal(agentPayload.id, "user-1");
  assert.equal(agentPayload.tv, 3);
  assert.equal(agentPayload.scope, "voice_agent");
  assert.equal(agentPayload.exp - agentPayload.iat, AGENT_TOKEN_TTL_SECONDS);
});

test("token response never exposes LiveKit or SIFRA secrets", () => {
  const session = createVoiceSession({ user: USER });
  const serialized = JSON.stringify(session);

  assert.equal(serialized.includes("test-api-secret-value"), false);
  assert.equal(serialized.includes("test-jwt-secret-value"), false);
  assert.equal(session.url, "wss://livekit.example.test");
  assert.equal(session.workoutId, null);
});

test("room names are unique and do not contain the raw user id", () => {
  const a = createRoomName("user-1");
  const b = createRoomName("user-1");
  assert.notEqual(a, b);
  assert.ok(a.startsWith("sifra-voice-"));
  assert.equal(a.includes("user-1"), false);
});

test("missing LiveKit configuration is a sanitized configuration error", () => {  const saved = process.env.LIVEKIT_API_SECRET;
  delete process.env.LIVEKIT_API_SECRET;
  try {
    assert.throws(
      () => createVoiceSession({ user: USER }),
      (error) =>
        error instanceof LiveKitConfigError &&
        error.statusCode === 503 &&
        !error.message.includes("test-api-secret-value"),
    );
  } finally {
    process.env.LIVEKIT_API_SECRET = saved;
  }
});

test("first name is sanitized and bounded", () => {
  assert.equal(firstNameOnly("Prathamesh S. Patil"), "Prathamesh");
  assert.equal(firstNameOnly("  "), "");
  assert.equal(firstNameOnly("<script>"), "script");
  assert.equal(firstNameOnly("José"), "José");
  assert.equal(firstNameOnly("A".repeat(80)).length, 40);
});
