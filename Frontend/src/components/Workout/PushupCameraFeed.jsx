import Camerafeed from "./Camerafeed";
import { CAMERA_PIPELINES } from "../../exercises/cameraPipelines";

/**
 * Push-up-specific camera experience.
 *
 * MediaPipe-33 is used for pose, repetition tracking and rule-based coaching.
 * The 215-feature Push-up model is NOT called: it requires the REHAB24-6
 * 26-joint skeleton that this camera cannot produce honestly.
 */
const PushupCameraFeed = (props) => (
  <Camerafeed {...props} pipeline={CAMERA_PIPELINES.pushup} />
);

export default PushupCameraFeed;
