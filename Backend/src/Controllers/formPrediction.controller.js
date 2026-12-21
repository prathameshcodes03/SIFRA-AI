const {
  MlServiceError,
  requestFormPredictionDetailed,
  requestFormQualityDetailed,
  requestSequencePrediction,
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
// Per-exercise form-quality (correct / incorrect). Additive; legacy
// `predictWorkoutForm` (/predict) and its contract are unchanged.
// ---------------------------------------------------------------------------

const SUPPORTED_FORM_QUALITY_EXERCISES = new Set(["squat", "plank", "lunges"]);   // no pushup

// Required numeric base measurements per exercise (matches shared feature
// engineering in ml-model/form_quality_predictor.py + MediaPipe output).
const FORM_QUALITY_REQUIRED_FEATURES = {
  squat: ["knee_angle","hip_angle","body_angle","symmetry_score","knee_asymmetry","hip_asymmetry","body_tilt"],
  plank: ["knee_angle","elbow_angle","hip_angle","body_angle","symmetry_score","hip_asymmetry","body_tilt"],
  lunges: ["left_knee_angle","right_knee_angle","left_hip_angle","right_hip_angle","knee_asymmetry","hip_asymmetry",
           "left_body_angle","right_body_angle","body_angle","body_tilt","symmetry_score"],
};
const FORBIDDEN_FEATURE_KEYS = new Set([
  "participant_id","recording_id","sample_id","original_frame_id","frame_id","repetition_id","split","source_dataset",
  "original_quality_label","form_label","label","forward_leg_inferred","landmark_visibility_invented","__proto__","constructor",
]);

const validateFormQualityFeatures = (body) => {
  if (!body || typeof body !== "object") return { error: "A JSON form-quality payload is required." };

  const exercise = String(body.exercise || "").trim().toLowerCase();
  if (!SUPPORTED_FORM_QUALITY_EXERCISES.has(exercise)) {
    return { error: "Exercise must be one of: squat, plank, or lunges." };
  }

  const features = body.features;
  if (!features || typeof features !== "object" || Array.isArray(features)) {
    return { error: "features must be an object of numeric pose measurements." };
  }

  // Reject prototype pollution + any attempted metadata / leakage injection.
  for (const key of Object.keys(features)) {
    if (FORBIDDEN_FEATURE_KEYS.has(key)) return { error: `forbidden feature key: ${key}` };
    const value = features[key];
    if (value === undefined || value === null) continue;   // required keys checked per-exercise below
    if (typeof value === "number" && !Number.isFinite(value)) return { error: `${key} must be a finite number.` };
    if (typeof value === "string" && value.trim() === "") return { error: `${key} must not be an empty string.` };
  }

  // Required per-exercise measurements must be present finite numbers.
  const required = FORM_QUALITY_REQUIRED_FEATURES[exercise] || [];
  for (const key of required) {
    const value = features[key];
    if (typeof value !== "number" || !Number.isFinite(value)) return { error: `${key} must be a finite number.` };
  }

  return { payload: { exercise, features } };
};

const predictWorkoutFormQuality = async (req, res) => {
  const validation = validateFormQualityFeatures(req.body);
  if (validation.error) return res.status(400).json({ success: false, message: validation.error });

  try {
    const result = await requestFormQualityDetailed(validation.payload);
    return res.status(200).json({
      success: true,
      exercise: validation.payload.exercise,
      prediction: result.prediction,          // correct | incorrect
      form_label: result.form_label || result.prediction,
      confidence: typeof result.confidence === "number" ? result.confidence : null,
      calibrated: result.calibrated === true,   // currently false; no uncalibrated-as-reliable
      feature_columns: result.feature_columns || null,
      label_mapping: result.label_mapping || { incorrect: 0, correct: 1 },
      model: result.model || null,
    });
  } catch (error) {
    if (error instanceof MlServiceError) {
      const statusCode = error.statusCode === 422 ? 400 : error.statusCode;
      return res.status(statusCode).json({ success: false, message: error.message });
    }
    console.error("FORM QUALITY PREDICTION ERROR:", error);
    return res.status(500).json({ success: false, message: "Unable to complete form-quality prediction." });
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

module.exports = {
  predictWorkoutForm,
  validatePredictionFeatures,
  predictWorkoutFormQuality,
  validateFormQualityFeatures,
  predictSequenceForm,
  validateSequenceFrames,
};
