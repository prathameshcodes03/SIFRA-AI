/**
 * Express -> video-inference service client.
 *
 * Mirrors `ml.service.js`: reads the service URL from the environment, keeps
 * the shared secret server-side, applies a timeout and normalizes errors.
 * Frames are forwarded as multipart/form-data and never logged.
 */
const DEFAULT_TIMEOUT_MS = 30000;

class VideoMlServiceError extends Error {
  constructor(message, statusCode) {
    super(message);
    this.name = "VideoMlServiceError";
    this.statusCode = statusCode;
  }
}

const getVideoPredictionUrl = () => {
  const serviceUrl = process.env.VIDEO_ML_SERVICE_URL;

  if (!serviceUrl) {
    throw new VideoMlServiceError("Video prediction service is not configured.", 503);
  }

  try {
    let normalizedUrl = serviceUrl.trim();
    if (!/^https?:\/\//i.test(normalizedUrl)) {
      normalizedUrl = `https://${normalizedUrl}`;
    }
    return new URL("/api/v1/predict", normalizedUrl).toString();
  } catch {
    throw new VideoMlServiceError("Video prediction service is not configured correctly.", 503);
  }
};

const getTimeoutMs = () => {
  const value = Number(process.env.VIDEO_ML_TIMEOUT_MS);
  return Number.isFinite(value) && value > 0 ? value : DEFAULT_TIMEOUT_MS;
};

const mapServiceStatus = (status) => {
  if (status === 413) return 413;
  if (status === 422) return 422;
  if (status === 503) return 503;
  if (status === 504) return 504;
  // 401 means OUR secret is wrong: an internal misconfiguration, not a client
  // authentication problem. Do not leak it as 401.
  return 502;
};

/**
 * @param {{exercise: string, frames: Array<{buffer: Buffer, mimetype: string, originalname?: string}>}} input
 * @returns {Promise<object>} validated inference payload
 */
const requestVideoFormPrediction = async ({ exercise, frames }) => {
  const url = getVideoPredictionUrl();
  const form = new FormData();
  form.append("exercise", exercise);
  for (const frame of frames) {
    const blob = new Blob([frame.buffer], { type: frame.mimetype || "image/jpeg" });
    form.append("frames", blob, frame.originalname || "frame.jpg");
  }

  const headers = {};
  if (process.env.VIDEO_ML_SERVICE_SECRET) {
    headers["X-Internal-Secret"] = process.env.VIDEO_ML_SERVICE_SECRET;
  }

  let response;
  try {
    response = await fetch(url, {
      method: "POST",
      body: form,
      headers,
      signal: AbortSignal.timeout(getTimeoutMs()),
    });
  } catch (error) {
    if (error?.name === "TimeoutError" || error?.name === "AbortError") {
      throw new VideoMlServiceError("Video prediction timed out.", 504);
    }
    throw new VideoMlServiceError("Video prediction service is unavailable.", 503);
  }

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const detail = payload?.detail;
    const message =
      (typeof detail === "string" ? detail : detail?.message) || "Video prediction failed.";
    throw new VideoMlServiceError(message, mapServiceStatus(response.status));
  }

  const valid =
    payload &&
    typeof payload.exercise === "string" &&
    typeof payload.status === "string" &&
    typeof payload.confidence === "number" &&
    ["assessed", "uncertain"].includes(payload.status);

  if (!valid) {
    throw new VideoMlServiceError("Video prediction service returned an invalid response.", 502);
  }

  return payload;
};

module.exports = {
  VideoMlServiceError,
  getVideoPredictionUrl,
  requestVideoFormPrediction,
};
