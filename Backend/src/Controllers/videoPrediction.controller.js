const multer = require("multer");

const {
  VideoMlServiceError,
  requestVideoFormPrediction,
} = require("../Services/videoMl.service");

const SUPPORTED_VIDEO_EXERCISES = new Set(["squat", "pushup"]);
const REQUIRED_FRAMES = 32;
const MAX_FRAME_BYTES = 2 * 1024 * 1024;

const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: MAX_FRAME_BYTES, files: REQUIRED_FRAMES },
  fileFilter: (_req, file, callback) => {
    if (file.mimetype !== "image/jpeg") {
      callback(new Error("frames must be image/jpeg"));
      return;
    }
    callback(null, true);
  },
});

const videoFrameUpload = upload.array("frames", REQUIRED_FRAMES);

/** Multer errors become a clean 400 instead of an unhandled middleware error. */
const handleVideoUpload = (req, res, next) => {
  videoFrameUpload(req, res, (error) => {
    if (!error) {
      next();
      return;
    }
    const message =
      error.code === "LIMIT_FILE_SIZE"
        ? "Each frame must be at most 2 MB."
        : error.code === "LIMIT_FILE_COUNT"
          ? `At most ${REQUIRED_FRAMES} frames are allowed.`
          : error.message || "Invalid frame upload.";
    res.status(400).json({ success: false, message });
  });
};

const predictVideoForm = async (req, res) => {
  if (process.env.VIDEO_PREDICTION_ENABLED === "false") {
    return res.status(503).json({ success: false, message: "Video assessment is disabled." });
  }

  const exercise = String(req.body?.exercise || "").trim().toLowerCase();
  if (!SUPPORTED_VIDEO_EXERCISES.has(exercise)) {
    return res.status(400).json({
      success: false,
      message: "Exercise must be one of: squat, pushup.",
    });
  }

  const frames = Array.isArray(req.files) ? req.files : [];
  if (frames.length !== REQUIRED_FRAMES) {
    return res.status(400).json({
      success: false,
      message: `Exactly ${REQUIRED_FRAMES} frames are required.`,
    });
  }

  try {
    const result = await requestVideoFormPrediction({ exercise, frames });

    // Do not echo frames, probabilities of internal paths or service secrets.
    return res.status(200).json({
      success: true,
      exercise: result.exercise,
      prediction: result.prediction ?? null,
      confidence: result.confidence,
      status: result.status,
      message: result.message,
      model_version: result.model_version,
      processing_time_ms: result.processing_time_ms,
    });
  } catch (error) {
    if (error instanceof VideoMlServiceError) {
      return res.status(error.statusCode).json({ success: false, message: error.message });
    }
    console.error("VIDEO FORM PREDICTION ERROR:", error);
    return res.status(500).json({ success: false, message: "Unable to complete video assessment." });
  }
};

module.exports = {
  predictVideoForm,
  handleVideoUpload,
  SUPPORTED_VIDEO_EXERCISES,
  REQUIRED_FRAMES,
};
