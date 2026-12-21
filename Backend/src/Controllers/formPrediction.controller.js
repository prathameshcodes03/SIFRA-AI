const {
  MlServiceError,
  requestFormPredictionDetailed,
  requestSequencePrediction,
  requestPushupMp33Prediction,
} = require("../Services/ml.service");

const SUPPORTED_EXERCISES = new Set(["squat", "pushup", "plank"]);
const ANGLE_FIELDS = ["knee_angle", "elbow_angle", "hip_angle", "body_angle"];
const SCORE_FIELDS = ["symmetry_score", "landmark_visibility"];

const validatePredictionFeatures = (body) => {
  if (!body || typeof body !== "object") {
    return { error: "A JSON prediction payload is required." };
  }

  const exercise = String(body.exercise || "").trim().toLowerCase();
  if (!SUPPORTED_EXERCISES.has(exercise)) {
    return {
      error: "Exercise must be one of: squat, pushup, or plank.",
    };
  }

  const features = { exercise };

  for (const field of ANGLE_FIELDS) {
    const value = body[field];
    if (typeof value !== "number" || !Number.isFinite(value)) {
      return { error: `${field} must be a finite number.` };
    }

    if (value < 0 || value > 360) {
      return { error: `${field} must be between 0 and 360.` };
    }

    features[field] = value;
  }

  for (const field of SCORE_FIELDS) {
    const value = body[field];
    if (typeof value !== "number" || !Number.isFinite(value)) {
      return { error: `${field} must be a finite number.` };
    }

    if (value < 0 || value > 1) {
      return { error: `${field} must be between 0 and 1.` };
    }

    features[field] = value;
  }

  return { features };
};

const predictWorkoutForm = async (req, res) => {
  const validation = validatePredictionFeatures(req.body);
  if (validation.error) {
    return res.status(400).json({
      success: false,
      message: validation.error,
    });
  }

  try {
    // Prediction label is returned exactly as produced by the trained model.
    const result = await requestFormPredictionDetailed(validation.features);

    const payload = {
      success: true,
      exercise: validation.features.exercise,
      prediction: result.prediction,
    };

    // Additive, optional: only present when the ML service supplies it.
    // Confidence is a diagnostic only - the model reports high confidence even
    // for poses outside its training distribution, so the frontend does not use
    // it as a trust signal.
    if (typeof result.confidence === "number") {
      payload.confidence = result.confidence;
    }
    if (result.probabilities) {
      payload.probabilities = result.probabilities;
    }

    return res.status(200).json(payload);
  } catch (error) {
    if (error instanceof MlServiceError) {
      return res.status(error.statusCode).json({
        success: false,
        message: error.message,
      });
    }

    console.error("FORM PREDICTION ERROR:", error);
    return res.status(500).json({
      success: false,
      message: "Unable to complete form prediction.",
    });
  }
};

// ---------------------------------------------------------------------------
// Sequence models (Squat: MediaPipe-33, Push-up: REHAB24-6 26-joint)
// ---------------------------------------------------------------------------
const SEQUENCE_FRAMES = 16;
const SEQUENCE_LANDMARKS = { squat: 33, pushup: 26 };

const validateSequenceFrames = (body, exercise) => {
  if (!body || typeof body !== "object") {
    return { error: "A JSON payload with frames is required." };
  }
  const expected = SEQUENCE_LANDMARKS[exercise];
  if (!expected) {
    return { error: "Exercise must be one of: squat, pushup." };
  }
  const { frames } = body;
  if (!Array.isArray(frames)) return { error: "frames must be an array." };
  if (frames.length !== SEQUENCE_FRAMES) {
    return { error: `exactly ${SEQUENCE_FRAMES} frames are required.` };
  }
  for (let i = 0; i < frames.length; i += 1) {
    const frame = frames[i];
    if (!Array.isArray(frame) || frame.length !== expected) {
      return { error: `frame ${i} must contain ${expected} landmarks.` };
    }
    for (let j = 0; j < frame.length; j += 1) {
      const landmark = frame[j];
      if (!Array.isArray(landmark) || landmark.length < 2) {
        return { error: `frame ${i} landmark ${j} needs at least x and y.` };
      }
      for (const value of landmark) {
        if (typeof value !== "number" || !Number.isFinite(value)) {
          return { error: `frame ${i} landmark ${j} contains a non-finite value.` };
        }
      }
    }
  }
  return { frames };
};

const predictSequenceForm = async (req, res) => {
  const exercise = String(req.params.exercise || "").trim().toLowerCase();
  const { frames, error } = validateSequenceFrames(req.body, exercise);
  if (error) return res.status(400).json({ message: error });
  try {
    const result = await requestSequencePrediction(exercise, frames);
    return res.json(result);
  } catch (serviceError) {
    if (serviceError instanceof MlServiceError) {
      return res.status(serviceError.statusCode).json({ message: serviceError.message });
    }
    console.error("SEQUENCE PREDICTION ERROR:", serviceError);
    return res.status(500).json({ message: "Sequence prediction failed." });
  }
};

// ---------------------------------------------------------------------------
// Separate MediaPipe-common-13 Push-up model (33 landmarks, 16 frames).
// Additive; the REHAB24-6 model above is unchanged.
// ---------------------------------------------------------------------------
const validatePushupMp33Frames = (body) => {
  if (!body || typeof body !== "object") return { error: "A JSON payload with frames is required." };
  const { frames } = body;
  if (!Array.isArray(frames)) return { error: "frames must be an array." };
  if (frames.length !== SEQUENCE_FRAMES) return { error: `exactly ${SEQUENCE_FRAMES} frames are required.` };
  for (let i = 0; i < frames.length; i += 1) {
    const frame = frames[i];
    if (!Array.isArray(frame) || frame.length !== 33) {
      return { error: `frame ${i} must contain 33 MediaPipe landmarks.` };
    }
    for (let j = 0; j < frame.length; j += 1) {
      const landmark = frame[j];
      if (!Array.isArray(landmark) || landmark.length < 2) {
        return { error: `frame ${i} landmark ${j} needs at least x and y.` };
      }
      for (const value of landmark) {
        if (typeof value !== "number" || !Number.isFinite(value)) {
          return { error: `frame ${i} landmark ${j} contains a non-finite value.` };
        }
      }
    }
  }
  return { frames };
};

const predictPushupMp33Sequence = async (req, res) => {
  const { frames, error } = validatePushupMp33Frames(req.body);
  if (error) return res.status(400).json({ message: error });
  try {
    return res.json(await requestPushupMp33Prediction(frames));
  } catch (serviceError) {
    if (serviceError instanceof MlServiceError) {
      return res.status(serviceError.statusCode).json({ message: serviceError.message });
    }
    console.error("PUSHUP MP33 PREDICTION ERROR:", serviceError);
    return res.status(500).json({ message: "Push-up prediction failed." });
  }
};

module.exports = {
  predictWorkoutForm,
  validatePredictionFeatures,
  predictSequenceForm,
  validateSequenceFrames,
  predictPushupMp33Sequence,
  validatePushupMp33Frames,
};
