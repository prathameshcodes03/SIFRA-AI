import Camerafeed from "./Camerafeed";
import { CAMERA_PIPELINES } from "../../exercises/cameraPipelines";

/**
 * Squat-specific camera experience.
 *
 * Mounted only for Squat. Switching exercise unmounts this component (and its
 * webcam stream, pose detector and animation loop) before the Push-up one
 * mounts, so two cameras are never open at once.
 */
const SquatCameraFeed = (props) => (
  <Camerafeed {...props} pipeline={CAMERA_PIPELINES.squat} />
);

export default SquatCameraFeed;
