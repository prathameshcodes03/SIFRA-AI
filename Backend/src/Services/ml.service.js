const ML_REQUEST_TIMEOUT_MS = 15000;

class MlServiceError extends Error {
  constructor(message, statusCode) {
    super(message);
    this.name = "MlServiceError";
    this.statusCode = statusCode;
  }
}

const getPredictionUrl = () => {
  const serviceUrl = process.env.ML_SERVICE_URL;

  if (!serviceUrl) {
    throw new MlServiceError(
      "ML prediction service is not configured.",
      503,
    );
  }

  try {
    let normalizedUrl = serviceUrl.trim();
    if (!/^https?:\/\//i.test(normalizedUrl)) {
      normalizedUrl = `https://${normalizedUrl}`;
    }
    return new URL("/predict", normalizedUrl).toString();
  } catch {
    throw new MlServiceError(
      "ML prediction service is not configured correctly.",
      503,
    );
  }
};

const getFormQualityUrl = () => {
  const serviceUrl = process.env.ML_SERVICE_URL;

  if (!serviceUrl) {
    throw new MlServiceError(
      "ML prediction service is not configured.",
      503,
    );
  }

  try {
    let normalizedUrl = serviceUrl.trim();
    if (!/^https?:\/\//i.test(normalizedUrl)) {
      normalizedUrl = `https://${normalizedUrl}`;
    }
    return new URL("/predict_form_quality", normalizedUrl).toString();
  } catch {
    throw new MlServiceError(
      "ML prediction service is not configured correctly.",
      503,
    );
  }
};

const requestFormPrediction = async (features) => {
  const result = await requestFormPredictionDetailed(features);
  return result.prediction;
};

/**
 * Same request as `requestFormPrediction`, but also returns the model's own
 * confidence so callers can log it.
 *
 * NOTE: confidence is reported ONLY when the service provides it. The shipped
 * model returns high confidence (0.70-1.00) even for poses far outside its
 * training distribution, so confidence is a diagnostic, NOT a trust signal -
 * see Frontend/src/exercises/modelSupport.js for the support envelope that is
 * used instead.
 */
const requestFormPredictionDetailed = async (features) => {
  const abortController = new AbortController();
  const timeout = setTimeout(
    () => abortController.abort(),
    ML_REQUEST_TIMEOUT_MS,
  );

  try {
    const headers = {
      "Content-Type": "application/json",
    };

    // Forward the shared secret to the ML service for authentication.
    const mlSecret = process.env.ML_SERVICE_SECRET;
    if (mlSecret) {
      headers["X-ML-Service-Secret"] = mlSecret;
    }

    const response = await fetch(getPredictionUrl(), {
      method: "POST",
      headers,
      body: JSON.stringify(features),
      signal: abortController.signal,
    });

    let responseBody;
    try {
      responseBody = await response.json();
    } catch {
      throw new MlServiceError(
        "ML prediction service returned an invalid response.",
        502,
      );
    }

    if (!response.ok) {
      console.error("ML SERVICE ERROR:", {
        status: response.status,
        response: responseBody,
      });

      throw new MlServiceError(
        "ML prediction service could not process this request.",
        502,
      );
    }

    if (
      responseBody.exercise !== features.exercise ||
      typeof responseBody.prediction !== "string" ||
      !responseBody.prediction.trim()
    ) {
      throw new MlServiceError(
        "ML prediction service returned an invalid response.",
        502,
      );
    }

    return {
      prediction: responseBody.prediction,
      // Optional, additive: absent on older ML deployments.
      confidence:
        typeof responseBody.confidence === "number" &&
        Number.isFinite(responseBody.confidence)
          ? responseBody.confidence
          : null,
      probabilities:
        responseBody.probabilities &&
        typeof responseBody.probabilities === "object"
          ? responseBody.probabilities
          : null,
    };
  } catch (error) {
    if (error instanceof MlServiceError) {
      throw error;
    }

    if (error.name === "AbortError") {
      throw new MlServiceError("ML prediction service timed out.", 504);
    }

    console.error("ML SERVICE CONNECTION ERROR:", error);
    throw new MlServiceError("ML prediction service is unavailable.", 503);
  } finally {
    clearTimeout(timeout);
  }
};


/**
 * Per-exercise form-quality (correct / incorrect) via FastAPI /predict_form_quality.
 * Additive; does not replace requestFormPrediction. Confidence is NOT forwarded
 * as trustworthy; it is only passed through if a number is actually returned,
 * and callers must check `calibrated`. Malformed responses -> MlServiceError.
 */
const requestFormQualityDetailed = async (payload) => {
  const abortController = new AbortController();
  const timeout = setTimeout(
    () => abortController.abort(),
    ML_REQUEST_TIMEOUT_MS,
  );

  try {
    const headers = { "Content-Type": "application/json" };
    const mlSecret = process.env.ML_SERVICE_SECRET;
    if (mlSecret) headers["X-ML-Service-Secret"] = mlSecret;

    const response = await fetch(getFormQualityUrl(), {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
      signal: abortController.signal,
    });

    let responseBody;
    try { responseBody = await response.json(); }
    catch { throw new MlServiceError("ML prediction service returned an invalid response.", 502); }

    if (!response.ok) {
      console.error("ML FORM-QUALITY ERROR:", { status: response.status, response: responseBody });
      throw new MlServiceError("ML form-quality service could not process this request.", response.status === 422 ? 422 : 502);
    }

    const validLabels = ["correct", "incorrect"];
    if (
      responseBody.exercise !== payload.exercise ||
      typeof responseBody.prediction !== "string" ||
      !validLabels.includes(responseBody.prediction)
    ) {
      throw new MlServiceError("ML prediction service returned an invalid response.", 502);
    }

    return {
      prediction: responseBody.prediction,
      confidence: typeof responseBody.confidence === "number" && Number.isFinite(responseBody.confidence) ? responseBody.confidence : null,
      calibrated: responseBody.calibrated === true,
      form_label: typeof responseBody.form_label === "string" ? responseBody.form_label : responseBody.prediction,
      feature_columns: Array.isArray(responseBody.feature_columns) ? responseBody.feature_columns : null,
      label_mapping: responseBody.label_mapping && typeof responseBody.label_mapping === "object" ? responseBody.label_mapping : { incorrect: 0, correct: 1 },
      model: typeof responseBody.model === "string" ? responseBody.model : null,
    };
  } catch (error) {
    if (error instanceof MlServiceError) throw error;
    if (error.name === "AbortError") throw new MlServiceError("ML prediction service timed out.", 504);
    console.error("ML FORM-QUALITY CONNECTION ERROR:", error);
    throw new MlServiceError("ML prediction service is unavailable.", 503);
  } finally { clearTimeout(timeout); }
};

const getSequenceUrl = (exercise) => {
  const serviceUrl = process.env.ML_SERVICE_URL;
  if (!serviceUrl) {
    throw new MlServiceError("ML prediction service is not configured.", 503);
  }
  try {
    let normalizedUrl = serviceUrl.trim();
    if (!/^https?:\/\//i.test(normalizedUrl)) normalizedUrl = `https://${normalizedUrl}`;
    return new URL(`/predict_${exercise}_sequence`, normalizedUrl).toString();
  } catch {
    throw new MlServiceError("ML prediction service is not configured correctly.", 503);
  }
};

const requestSequencePrediction = async (exercise, frames) => {
  const abortController = new AbortController();
  const timeout = setTimeout(() => abortController.abort(), ML_REQUEST_TIMEOUT_MS);
  try {
    const headers = { "Content-Type": "application/json" };
    const mlSecret = process.env.ML_SERVICE_SECRET;
    if (mlSecret) headers["X-ML-Service-Secret"] = mlSecret;
    const response = await fetch(getSequenceUrl(exercise), {
      method: "POST", headers, body: JSON.stringify({ frames }),
      signal: abortController.signal,
    });
    let body;
    try { body = await response.json(); }
    catch { throw new MlServiceError("ML prediction service returned an invalid response.", 502); }
    if (!response.ok) {
      console.error("ML SEQUENCE ERROR:", { exercise, status: response.status, response: body });
      throw new MlServiceError("ML sequence service could not process this request.",
        response.status === 422 ? 422 : 502);
    }
    if (body.exercise !== exercise || !["correct", "incorrect"].includes(body.prediction) ||
        ![0, 1].includes(body.label) || typeof body.probability_correct !== "number" ||
        !Number.isFinite(body.probability_correct)) {
      throw new MlServiceError("ML prediction service returned an invalid response.", 502);
    }
    return {
      exercise, prediction: body.prediction, label: body.label,
      probability_correct: body.probability_correct,
      calibrated: body.calibrated === true,
      model: typeof body.model === "string" ? body.model : null,
      input_schema: typeof body.input_schema === "string" ? body.input_schema : null,
    };
  } catch (error) {
    if (error instanceof MlServiceError) throw error;
    if (error.name === "AbortError") throw new MlServiceError("ML prediction service timed out.", 504);
    console.error("ML SEQUENCE CONNECTION ERROR:", error);
    throw new MlServiceError("ML prediction service is unavailable.", 503);
  } finally { clearTimeout(timeout); }
};

module.exports = {
  MlServiceError,
  requestFormPrediction,
  requestFormPredictionDetailed,
  requestFormQualityDetailed,
  requestSequencePrediction,
};
