const express = require("express");
const {
  predictWorkoutForm,
  predictSequenceForm,
  predictPushupMp33Sequence,
} = require("../Controllers/formPrediction.controller");
const {
  predictVideoForm,
  handleVideoUpload,
} = require("../Controllers/videoPrediction.controller");
const { protectRoute } = require("../Middlewares/auth.middleware");

const { mlPredictionLimiter } = require("../Middlewares/rateLimiter");

const router = express.Router();

router.post("/predict", mlPredictionLimiter, predictWorkoutForm);

// Sequence model: /predict_sequence/squat (the REHAB24-6 Push-up model was retired)
router.post("/predict_sequence/:exercise", mlPredictionLimiter, predictSequenceForm);

// Separate MediaPipe-common-13 Push-up model (16 frames x 33 landmarks).
router.post("/predict_pushup_mp33_sequence", mlPredictionLimiter, predictPushupMp33Sequence);

// Video-based assessment of the frozen Squat/Push-up models. Additive: the
// angle-based routes above are unchanged. Authenticated and rate-limited.
router.post(
  "/video-predict",
  protectRoute,
  mlPredictionLimiter,
  handleVideoUpload,
  predictVideoForm,
);

module.exports = router;

