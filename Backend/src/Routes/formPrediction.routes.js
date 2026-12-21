const express = require("express");
const {
  predictWorkoutForm,
  predictWorkoutFormQuality,
  predictSequenceForm,
} = require("../Controllers/formPrediction.controller");
const {
  predictVideoForm,
  handleVideoUpload,
} = require("../Controllers/videoPrediction.controller");
const { protectRoute } = require("../Middlewares/auth.middleware");

const { mlPredictionLimiter } = require("../Middlewares/rateLimiter");

const router = express.Router();

router.post("/predict", mlPredictionLimiter, predictWorkoutForm);

router.post("/predict_form_quality", mlPredictionLimiter, predictWorkoutFormQuality);

// Sequence models: /predict_sequence/squat | /predict_sequence/pushup
router.post("/predict_sequence/:exercise", mlPredictionLimiter, predictSequenceForm);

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

