const express = require("express");

const router = express.Router();

const {
  generateSpeech,
} = require("../Services/elevenLabsService");

const { voiceLimiter, voiceTokenLimiter } = require("../Middlewares/rateLimiter");
const { protectRoute } = require("../Middlewares/auth.middleware");
const { createVoiceToken } = require("../Controllers/voice.controller");

// POST /api/voice/token - authenticated, short-lived LiveKit participant token.
// Never returns LiveKit API keys or secrets.
router.post("/token", protectRoute, voiceTokenLimiter, createVoiceToken);

// POST /api/voice/coaching - authenticated and rate-limited to protect
// ElevenLabs credits from anonymous abuse.
router.post("/coaching", protectRoute, voiceLimiter, async (req, res) => {
  try {
    const { text } = req.body;

    if (!text) {
      return res.status(400).json({
        success: false,
        message: "Text is required",
      });
    }

    const audioBuffer = await generateSpeech(text);

    res.set({
      "Content-Type": "audio/mpeg",
      "Content-Length": audioBuffer.length,
      "Cache-Control": "no-cache",
    });

    return res.send(audioBuffer);

  } catch (error) {
    console.error("Voice Coaching Error:", {
      name: error.name,
      message: error.message,
    });

    return res.status(500).json({
      success: false,
      message: "Failed to generate voice coaching",
    });
  }
});


module.exports = router;