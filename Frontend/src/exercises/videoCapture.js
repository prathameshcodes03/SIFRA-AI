/**
 * Camera frame sampling for the video models.
 *
 * Frames are resized to 224x224 RGB (the training cache resolution) and
 * encoded as JPEG data URLs. Sampling is synchronous and cheap; encoding is
 * deferred to submission time. The original camera stream is never stored.
 */
export const FRAME_SIZE = 224;
export const FRAME_JPEG_QUALITY = 0.85;

export function createFrameSampler({ size = FRAME_SIZE, quality = FRAME_JPEG_QUALITY } = {}) {
  let canvas = null;
  let context = null;

  const ensureCanvas = () => {
    if (canvas) return;
    canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    context = canvas.getContext("2d");
  };

  return {
    /** Returns a JPEG data URL, or null while the video has no frames. */
    sample(video) {
      if (!video || video.readyState < 2 || !video.videoWidth || !video.videoHeight) return null;
      ensureCanvas();
      // Squash the full frame into a square, matching a plain resize. The
      // original cache-build code is not in the repository, so exact
      // crop-vs-resize parity with training cannot be guaranteed.
      context.drawImage(video, 0, 0, size, size);
      return canvas.toDataURL("image/jpeg", quality);
    },

    dispose() {
      if (canvas) {
        canvas.width = 0;
        canvas.height = 0;
      }
      canvas = null;
      context = null;
    },
  };
}

/** Convert a JPEG data URL to a Blob for multipart upload. */
export async function dataUrlToBlob(dataUrl) {
  const response = await fetch(dataUrl);
  return response.blob();
}
