import Camerafeed from "./Camerafeed";
import { CAMERA_PIPELINES } from "../../exercises/cameraPipelines";

/**
 * Push-up-specific camera experience.
 *
 * MediaPipe-33 drives pose, repetition tracking, rule-based coaching and the
 * separate common-13 Push-up classifier. The original REHAB24-6 26-joint model
 * is retired from active inference.
 */
const PushupCameraFeed = (props) => (
  <Camerafeed {...props} pipeline={CAMERA_PIPELINES.pushup} />
);

export default PushupCameraFeed;
