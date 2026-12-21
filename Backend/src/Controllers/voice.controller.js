const { prisma } = require("../data/db");
const {
  LiveKitConfigError,
  createVoiceSession,
} = require("../Services/livekitToken.service");

/**
 * POST /api/voice/token
 * Authenticated SIFRA user -> short-lived LiveKit participant token.
 * The response never contains LiveKit or SIFRA secrets.
 */
const createVoiceToken = async (req, res) => {
  try {
    const userId = req.user?.id;
    if (!userId) {
      return res.status(401).json({ success: false, message: "Not authenticated" });
    }

    const requestedWorkoutId =
      typeof req.body?.workoutId === "string" && req.body.workoutId.trim()
        ? req.body.workoutId.trim()
        : null;

    const user = await prisma.user.findUnique({
      where: { id: userId },
      select: { id: true, fullName: true, tokenVersion: true },
    });
    if (!user) {
      return res.status(401).json({ success: false, message: "Invalid or expired token" });
    }

    let workoutId = null;
    if (requestedWorkoutId) {
      const workout = await prisma.workout.findUnique({
        where: { id: requestedWorkoutId },
        select: { id: true, userId: true },
      });
      if (!workout || workout.userId !== user.id) {
        return res.status(404).json({ success: false, message: "Workout not found." });
      }
      workoutId = workout.id;
    }

    const session = createVoiceSession({ user, workoutId });

    return res.status(200).json({
      success: true,
      token: session.token,
      url: session.url,
      roomName: session.roomName,
      participantIdentity: session.participantIdentity,
      expiresIn: session.expiresIn,
      workoutId: session.workoutId,
    });
  } catch (error) {
    if (error instanceof LiveKitConfigError) {
      return res.status(error.statusCode).json({ success: false, message: error.message });
    }
    console.error("VOICE TOKEN ERROR:", {
      name: error.name,
      message: error.message,
    });
    return res.status(500).json({ success: false, message: "Unable to start voice session." });
  }
};

module.exports = { createVoiceToken };
