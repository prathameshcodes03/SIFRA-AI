const crypto = require("crypto");
const jwt = require("jsonwebtoken");

/**
 * LiveKit voice-token issuance.
 *
 * The frontend never sees the LiveKit API key/secret. The Express backend
 * signs a short-lived participant token and embeds a separately scoped,
 * short-lived SIFRA agent token in the agent-dispatch metadata. Only the
 * dispatched agent receives that metadata (it is not room-visible).
 */

const PARTICIPANT_TOKEN_TTL_SECONDS = 300; // 5 minutes
const AGENT_TOKEN_TTL_SECONDS = 900; // 15 minutes
const DEFAULT_AGENT_NAME = "sifra-voice-coach";

class LiveKitConfigError extends Error {
  constructor(message = "Voice service is not configured.") {
    super(message);
    this.name = "LiveKitConfigError";
    this.statusCode = 503;
  }
}

const getLiveKitConfig = () => {
  const url = (process.env.LIVEKIT_URL || "").trim();
  const apiKey = (process.env.LIVEKIT_API_KEY || "").trim();
  const apiSecret = (process.env.LIVEKIT_API_SECRET || "").trim();
  const agentName = (process.env.LIVEKIT_AGENT_NAME || DEFAULT_AGENT_NAME).trim();

  if (!url || !apiKey || !apiSecret) {
    throw new LiveKitConfigError();
  }

  return { url, apiKey, apiSecret, agentName };
};

/**
 * Unguessable, user-scoped room name. The random UUID prevents an unrelated
 * user from joining by guessing a room, and the user hash makes the room
 * attributable in logs without exposing the raw user id.
 */
const createRoomName = (userId) => {
  const userTag = crypto
    .createHash("sha256")
    .update(String(userId))
    .digest("hex")
    .slice(0, 10);
  return `sifra-voice-${userTag}-${crypto.randomUUID()}`;
};

/** Short-lived SIFRA JWT the agent uses to call the Express API. */
const createAgentAccessToken = ({ userId, tokenVersion = 0 }) => {
  const secret = process.env.JWT_SECRET;
  if (!secret) {
    throw new LiveKitConfigError("Voice service authentication is not configured.");
  }
  return jwt.sign(
    { id: userId, tv: tokenVersion ?? 0, scope: "voice_agent" },
    secret,
    { expiresIn: AGENT_TOKEN_TTL_SECONDS },
  );
};

/**
 * First name only, for a natural greeting. Never send the full profile or
 * email to the agent. Unicode letters are kept; unexpected characters are
 * stripped and the value is bounded.
 */
const firstNameOnly = (fullName) => {
  const first = String(fullName || "").trim().split(/\s+/)[0] || "";
  return first.replace(/[^\p{L}\p{M}.'-]/gu, "").slice(0, 40);
};

const createParticipantToken = ({
  userId,
  userName,
  roomName,
  agentName,
  agentToken,
  workoutId = null,
}) => {
  const config = getLiveKitConfig();
  const now = Math.floor(Date.now() / 1000);
  const identity = `user-${userId}-${crypto.randomBytes(4).toString("hex")}`;

  const agentMetadata = {
    user_id: userId,
    agent_token: agentToken,
  };
  const firstName = firstNameOnly(userName);
  if (firstName) agentMetadata.first_name = firstName;
  if (workoutId) agentMetadata.workout_id = workoutId;

  const payload = {
    name: userName || "SIFRA User",
    video: {
      roomJoin: true,
      room: roomName,
      canPublish: true,
      canSubscribe: true,
      canPublishData: true,
    },
    roomConfig: {
      agents: [
        {
          agentName: agentName || config.agentName,
          metadata: JSON.stringify(agentMetadata),
        },
      ],
    },
    sub: identity,
    iss: config.apiKey,
    nbf: now,
    exp: now + PARTICIPANT_TOKEN_TTL_SECONDS,
  };

  return {
    token: jwt.sign(payload, config.apiSecret, {
      algorithm: "HS256",
      noTimestamp: true,
    }),
    url: config.url,
    roomName,
    participantIdentity: identity,
    expiresIn: PARTICIPANT_TOKEN_TTL_SECONDS,
  };
};

/**
 * Build everything the frontend needs to start a voice session.
 * Never returns the LiveKit API key, API secret or SIFRA JWT secret.
 */
const createVoiceSession = ({ user, workoutId = null }) => {
  const roomName = createRoomName(user.id);
  const agentToken = createAgentAccessToken({
    userId: user.id,
    tokenVersion: user.tokenVersion,
  });
  const config = getLiveKitConfig();
  const participant = createParticipantToken({
    userId: user.id,
    userName: user.fullName,
    roomName,
    agentName: config.agentName,
    agentToken,
    workoutId,
  });

  return { ...participant, workoutId: workoutId || null };
};

module.exports = {
  LiveKitConfigError,
  PARTICIPANT_TOKEN_TTL_SECONDS,
  AGENT_TOKEN_TTL_SECONDS,
  getLiveKitConfig,
  createRoomName,
  firstNameOnly,
  createAgentAccessToken,
  createParticipantToken,
  createVoiceSession,
};
