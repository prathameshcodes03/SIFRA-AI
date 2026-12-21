/**
 * Authenticated video-assessment request.
 *
 * Goes through the Node backend (/api/workout/video-predict); the inference
 * service URL and its secret never reach the browser. Frames are sent as
 * multipart/form-data, never as base64 JSON.
 */
import api from "../api/axios";
import { dataUrlToBlob } from "./videoCapture";

export const VIDEO_PREDICTION_TIMEOUT_MS = 30000;

export async function requestVideoAssessment({ exercise, frameDataUrls }) {
  const blobs = await Promise.all(frameDataUrls.map(dataUrlToBlob));
  const form = new FormData();
  form.append("exercise", exercise);
  blobs.forEach((blob, index) => {
    form.append("frames", blob, `frame_${String(index).padStart(2, "0")}.jpg`);
  });

  // Do not set Content-Type manually: the browser must add the multipart
  // boundary.
  const response = await api.post("/api/workout/video-predict", form, {
    timeout: VIDEO_PREDICTION_TIMEOUT_MS,
  });
  return response.data;
}
