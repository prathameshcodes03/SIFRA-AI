import React, { useState, useRef, useEffect } from "react";
import { CheckCircle2, RefreshCw, VideoOff } from "lucide-react";
import Webcam from "react-webcam";
import { useNavigate } from "react-router-dom";
import { useWorkout } from "../../Context/WorkoutContext";
import api from "../../api/axios";

import {
  initializePoseDetector,
  detectPose,
  disposePoseDetector,
} from "../../mediapipe/poseDetector";
import {
  CAMERA_STATUS,
  describeCameraError,
  trackingStatusCopy,
} from "./cameraStatus";

import { DrawingUtils } from "@mediapipe/tasks-vision";
import {
  extractExerciseFeatures,
  evaluateFormRuleBased,
  getPoseReliability,
  normalizeExerciseName,
} from "../../exercises/featureExtractor";
import { createRepTracker, PHASE } from "../../exercises/repTracker";
import {
  CORRECT_LABEL_BY_EXERCISE,
  POSE_UNRELIABLE,
  isLabelForExercise,
} from "../../exercises/coaching";
import { isWithinModelSupport } from "../../exercises/modelSupport";
import { createAccuracyTracker } from "../../exercises/accuracyTracker";
import {
  createVisibilityWarningController,
  VISIBILITY_FAILURE_REASONS,
} from "../../exercises/visibilityWarning";
import {
  POSE_VISIBILITY,
  createPoseVisibilityController,
} from "../../exercises/poseVisibility";
import { assessForm } from "../../exercises/formAssessmentByExercise";
import { createSequenceAssessor } from "../../exercises/sequenceAssessment";
import { getCameraPipeline } from "../../exercises/cameraPipelines";
import { createFeedbackEngine } from "../../exercises/feedbackEngine";
import { createCoachDiagnostics } from "../../utils/diagnostics";
import { createLatestOnlyGuard } from "../../utils/latestOnly";
import { createWorkoutSessionKey } from "../../voice/completionVoice";
import { createVideoWindow } from "../../exercises/videoWindow";
import { createFrameSampler } from "../../exercises/videoCapture";
import { requestVideoAssessment } from "../../exercises/videoPrediction";
import {
  isVideoAssessable,
  describeVideoAssessment,
  describeVideoError,
  VIDEO_ASSESSMENT_STATUS,
} from "../../exercises/videoFeedback";

/** ML classification cadence. Form is not a per-frame signal. */
const PREDICT_INTERVAL_MS = 600;

const Camerafeed = ({
  exercise = "squat",
  workoutId = null,
  sets = 3,
  reps = 10,
  paused = false,
  pipeline = null,
  onFormFeedback,
  onWorkoutComplete,
  nextWorkout = null,
}) => {
  const canonicalExercise = normalizeExerciseName(exercise);
  // Exercise-specific camera/ML contract. The wrappers pass a frozen config;
  // direct callers fall back to the registry.
  const activePipeline = pipeline || getCameraPipeline(canonicalExercise);
  const [cameraOn, setCameraOn] = useState(true);
  const [completedInfo, setCompletedInfo] = useState(null);
  const [saving, setSaving] = useState(false);
  const [livePrediction, setLivePrediction] = useState(null);
  const [liveAccuracy, setLiveAccuracy] = useState(null);
  // Video-model assessment (Squat/Push-up only). Additive to the angle-based
  // live prediction above and never blocks the camera loop.
  const [videoAssessment, setVideoAssessment] = useState(null);
  const [videoStatus, setVideoStatus] = useState(VIDEO_ASSESSMENT_STATUS.IDLE);
  // ML sequence-model assessment (Squat): ANALYZING/GOOD/FORM_ISSUE/UNCERTAIN/ERROR/UNAVAILABLE
  const [sequenceAssessment, setSequenceAssessment] = useState({ status: "IDLE", rep: null, result: null, message: "" });
  const [cameraStatus, setCameraStatus] = useState(
    CAMERA_STATUS.REQUESTING_PERMISSION,
  );
  const [cameraError, setCameraError] = useState(null);
  const [cameraAttempt, setCameraAttempt] = useState(0);
  const [saveError, setSaveError] = useState(null);

  // Rep/set tracking state (mirrors of the tracker, updated per frame)
  const [currentSet, setCurrentSet] = useState(1);
  const [completedReps, setCompletedReps] = useState(0);
  const [phase, setPhase] = useState(PHASE.UP);
  const [exerciseCompleted, setExerciseCompleted] = useState(false);
  const [isCompleting, setIsCompleting] = useState(false);
  const [showSetComplete, setShowSetComplete] = useState(false);

  const { completeWorkout } = useWorkout();
  const navigate = useNavigate();

  const webcamRef = useRef(null);
  const canvasRef = useRef(null);
  const requestRef = useRef(null);
  const lastPredictionTimeRef = useRef(0);
  const predictionInFlightRef = useRef(false);
  // Drops superseded async prediction responses (stale pose data).
  const predictionGuardRef = useRef(null);
  // State-aware coaching for push-up and plank: speaks on label CHANGES, not
  // on the 600ms prediction cadence.
  const completionSentRef = useRef(false);
  const mountedRef = useRef(true);
  // Read inside the camera loop without re-binding it on every render.
  const pausedRef = useRef(paused);
  pausedRef.current = paused;
  const cameraSessionRef = useRef(0);
  const detectorReadyRef = useRef(false);
  const mediaReadyRef = useRef(false);

  // Accuracy is scored PER COMPLETED REPETITION, from the same verdict the
  // coach speaks - never per sampled frame. Counting frames measured the
  // user's timeline instead of their form (the model has no standing pose in
  // its training data, so every frame between reps was scored as "shallow"),
  // which is why a good set used to report 0%.
  const accuracyTrackerRef = useRef(null);
  const liveAccuracyRef = useRef(null);
  // Most recent model verdict that is genuinely judgeable for this exercise:
  // its own label AND a frame inside the model's training envelope. Used to
  // score repetitions for the exercises that have no geometry assessment
  // (push-up, plank).
  const lastModelVerdictRef = useRef(null);

  // Live mirrors of the tracker to avoid re-renders when nothing changed.
  const lastSetRepsRef = useRef(0);
  const lastSetsRef = useRef(1);
  const repsRef = useRef(reps);
  repsRef.current = reps;
  const trackerRef = useRef(null);
  const sequenceAssessorRef = useRef(null);
  const repCounterRef = useRef(0);
  const phaseRef = useRef(PHASE.UP);
  const gateRef = useRef(null);
  const finishHandlerRef = useRef(null);
  // Video-assessment state kept in refs so the camera loop never re-binds.
  const videoWindowRef = useRef(null);
  const frameSamplerRef = useRef(null);
  const videoSubmitRef = useRef(null);
  // Reports "the ENTIRE workout is done" - never per set, never between
  // exercises. Ref-held so re-renders cannot replay the announcement.
  const completionHandlerRef = useRef(null);
  // Stable id for this workout attempt: identical across re-renders, unique
  // for a genuinely new session.
  const workoutSessionKeyRef = useRef(null);
  if (workoutSessionKeyRef.current === null) {
    workoutSessionKeyRef.current = createWorkoutSessionKey(workoutId, exercise);
  }
  const feedbackHandlerRef = useRef(null);
  const setFlashTimerRef = useRef(null);

  // Edge-triggered camera-visibility warning. Held in a ref so that re-renders,
  // effect restarts and prediction responses can never reset its cooldown.
  const visibilityWarningRef = useRef(null);
  // Visibility state machine: PERSON_DETECTED / PARTIALLY_VISIBLE / NOT_DETECTED.
  // Gates all exercise analysis on a confirmed, reliable pose.
  const poseVisibilityRef = useRef(null);
  // Feedback engine: decides what coaching feedback to speak, when, and how
  // often. Runs every frame on pose features, independent of ML predictions.
  const feedbackEngineRef = useRef(null);
  // EMA-smoothed knee angle from the rep tracker: the movement evidence the
  // squat assessment needs, available without waiting for any prediction.
  const smoothedKneeAngleRef = useRef(null);
  // Deepest knee angle of the current rep attempt, used by form assessment.
  const deepestKneeAngleRef = useRef(null);
  // Deepest frame of the rep in progress; judged once the rep completes.
  const squatRepRef = useRef(null);
  // Completed rep awaiting a coaching decision from the next prediction.
  const pendingRepRef = useRef(null);
  // Dev-only, self-disabling in production builds.
  const diagnosticsRef = useRef(null);

  if (trackerRef.current === null) {
    trackerRef.current = createRepTracker({
      exercise,
      requiredSets: sets,
      requiredReps: reps,
    });
    visibilityWarningRef.current = createVisibilityWarningController();
    poseVisibilityRef.current = createPoseVisibilityController();
    feedbackEngineRef.current = createFeedbackEngine();
    predictionGuardRef.current = createLatestOnlyGuard();
    diagnosticsRef.current = createCoachDiagnostics();
    accuracyTrackerRef.current = createAccuracyTracker({ exercise });
  }

  // Video-assessment capture window: fresh per exercise, disposed on unmount.
  useEffect(() => {
    videoWindowRef.current = createVideoWindow();
    frameSamplerRef.current = createFrameSampler();
    setVideoAssessment(null);
    setVideoStatus(VIDEO_ASSESSMENT_STATUS.IDLE);
    return () => {
      frameSamplerRef.current?.dispose();
      frameSamplerRef.current = null;
    };
  }, [exercise]);

  const videoConstraints = activePipeline?.cameraConstraints || {
    facingMode: "user",
    width: 1280,
    height: 720,
  };

  const stopCameraStream = () => {
    const stream = webcamRef.current?.video?.srcObject;
    stream?.getTracks?.().forEach((track) => track.stop());
  };

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!cameraOn) {
      detectorReadyRef.current = false;
      disposePoseDetector();
      return undefined;
    }

    const session = ++cameraSessionRef.current;
    let cancelled = false;

    detectorReadyRef.current = false;
    mediaReadyRef.current = false;
    setCameraStatus(CAMERA_STATUS.REQUESTING_PERMISSION);
    setCameraError(null);

    initializePoseDetector()
      .then(() => {
        if (cancelled || session !== cameraSessionRef.current) return;
        detectorReadyRef.current = true;
        setCameraStatus(
          mediaReadyRef.current
            ? CAMERA_STATUS.WAITING_FOR_POSE
            : CAMERA_STATUS.INITIALIZING_TRACKER,
        );
      })
      .catch((error) => {
        console.error("Pose detector initialization failed:", error);
        if (cancelled || session !== cameraSessionRef.current) return;
        setCameraError(
          "Pose tracking could not start. Check your connection and try again.",
        );
        setCameraStatus(CAMERA_STATUS.TRACKER_ERROR);
      });

    return () => {
      cancelled = true;
      cameraSessionRef.current += 1;
      if (requestRef.current) cancelAnimationFrame(requestRef.current);
      if (setFlashTimerRef.current) clearTimeout(setFlashTimerRef.current);
      visibilityWarningRef.current?.reset();
      poseVisibilityRef.current?.reset();
      disposePoseDetector();
    };
  }, [cameraAttempt, cameraOn]);

  // Rebuild trackers when the exercise or its targets change.
  useEffect(() => {    trackerRef.current = createRepTracker({
      exercise,
      requiredSets: sets,
      requiredReps: reps,
    });
    phaseRef.current = PHASE.UP;
    completionSentRef.current = false;
    accuracyTrackerRef.current = createAccuracyTracker({ exercise });
    liveAccuracyRef.current = null;
    lastModelVerdictRef.current = null;
    lastSetRepsRef.current = 0;
    lastSetsRef.current = 1;
    // A new exercise must not inherit the previous one's warning cooldown or
    // smoothed movement history.
    visibilityWarningRef.current?.reset();
    poseVisibilityRef.current?.reset();
    smoothedKneeAngleRef.current = null;
    squatRepRef.current?.reset();
    // Fresh ML sequence session per exercise: the Squat model consumes
    // MediaPipe-33 windows; Push-up live inference is unavailable because the
    // model requires the REHAB24-6 26-joint schema (see pushup_compat.py).
    repCounterRef.current = 0;
    if (activePipeline?.sequenceMlEnabled) {
      sequenceAssessorRef.current = createSequenceAssessor({
        exercise: canonicalExercise,
        fetchImpl: fetch,
        apiBase: api.defaults.baseURL || "",
        onState: (state) => {
          if (mountedRef.current) setSequenceAssessment(state);
        },
      });
      sequenceAssessorRef.current.startSession();
      setSequenceAssessment({ status: "IDLE", rep: null, result: null, message: "" });
    } else {
      sequenceAssessorRef.current = null;
      setSequenceAssessment({
        status: activePipeline?.mlUnavailableMessage ? "UNAVAILABLE" : "IDLE",
        rep: null,
        result: null,
        message: activePipeline?.mlUnavailableMessage || "",
      });
    }
    predictionGuardRef.current?.invalidate();
    // A different exercise is a different attempt: it must be eligible to
    // announce its own completion later.
    workoutSessionKeyRef.current = createWorkoutSessionKey(workoutId, exercise);
    pendingRepRef.current = null;
    setCurrentSet(1);
    setCompletedReps(0);
    setPhase(PHASE.UP);
    setExerciseCompleted(false);
    setIsCompleting(false);
    setShowSetComplete(false);
    setLivePrediction(null);
    setLiveAccuracy(null);
    setSaveError(null);
    // `workoutId` is read only to build a fresh session key; the reset is
    // intentionally keyed to the exercise and its targets.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exercise, sets, reps]);

  /**
   * Record the form verdict for one completed repetition.
   *
   * A verdict that could not be judged (null) is skipped entirely: an
   * unmeasurable repetition is excluded from the denominator, never scored as
   * incorrect form.
   */
  const recordFormVerdict = (label) => {
    const tracker = accuracyTrackerRef.current;
    if (!tracker) return null;

    const snapshot = tracker.record(label);
    if (!snapshot) return null;

    liveAccuracyRef.current = snapshot.accuracy;
    setLiveAccuracy(snapshot.accuracy);
    return snapshot;
  };

  /**
   * Announce the finished session.
   *
   * The announcement used to be made ONLY when nothing else was left in the
   * plan, so completing a workout in a plan that still had another exercise
   * in it was completely silent - no audio, no message. Finishing a session
   * is always worth announcing, whatever happens next.
   */
  const announceCompletion = async (accuracy) => {
    const handler = completionHandlerRef.current;
    if (typeof handler !== "function") return;

    const announce = handler({
      workoutKey: workoutSessionKeyRef.current,
      exercise,
      accuracy,
    });

    // Hold the completion screen until the announcement settles so it is
    // heard in full and the message stays readable. Bounded by the
    // announcer's own timeout, and the existing buttons stay available.
    if (announce && typeof announce.then === "function") {
      await announce;
    }
  };

  const completeExercise = async () => {
    if (completionSentRef.current) return;
    completionSentRef.current = true;
    const completionSessionKey = workoutSessionKeyRef.current;

    setExerciseCompleted(true);
    setIsCompleting(true);
    stopCameraStream();
    setCameraOn(false);

    const {
      totalPredictions: total,
      correctPredictions: correct,
      accuracy: sessionAccuracy,
    } = accuracyTrackerRef.current?.snapshot() ?? {
      totalPredictions: 0,
      correctPredictions: 0,
      accuracy: null,
    };

    try {
      await completeWorkout({
        workoutId,
        exercise,
        sets,
        reps,
        totalPredictions: total,
        correctPredictions: correct,
        accuracy: sessionAccuracy,
      });

      // The user may have restarted or moved to another exercise while this
      // request was in flight. Its old response must not replace the new
      // workout screen or navigate away from it.
      if (
        !mountedRef.current ||
        completionSessionKey !== workoutSessionKeyRef.current
      ) {
        return;
      }

      setCompletedInfo({
        exercise,
        accuracy: sessionAccuracy,
      });

      const hasNextExercise = Boolean(nextWorkout);

      // Completion audio is reserved for the FINAL workout result. An
      // individual exercise still gets visual confirmation before the next
      // route opens, but it must not receive a false "workout complete" cue.
      if (!hasNextExercise) {
        await announceCompletion(sessionAccuracy);
        navigate("/Dashboard");
        return;
      }

      // Auto-advance to the next outstanding exercise.
      const next = nextWorkout;
      navigate(
        `/Workout?exercise=${encodeURIComponent(
          next.exercise.toLowerCase()
        )}&workoutId=${next.id}&sets=${next.sets}&reps=${next.reps}`
      );
    } catch (err) {
      console.error("Failed to complete exercise:", err);
      if (
        !mountedRef.current ||
        completionSessionKey !== workoutSessionKeyRef.current
      ) {
        return;
      }
      completionSentRef.current = false;
      setIsCompleting(false);
      setCameraOn(true);
      setSaveError("We could not save this exercise. Please try again.");
    }
  };

  // Keep the newest handler reachable from the rAF loop without re-binding it.
  finishHandlerRef.current = completeExercise;
  feedbackHandlerRef.current = onFormFeedback;
  // Kept in a ref for the same reason: a parent re-render must not re-bind the
  // camera loop, and must not restart a completion announcement.
  completionHandlerRef.current = onWorkoutComplete;

  useEffect(() => {
    if (!cameraOn) {
      visibilityWarningRef.current?.reset();
      poseVisibilityRef.current?.reset();
      return undefined;
    }

    const updateRepsFromFeatures = (features, nowMs, reliable) => {
      const tracker = trackerRef.current;
      if (!tracker) return;

      // `reliable` is forwarded so the tracker can refuse to act on a frame
      // whose pose the camera loop already knows is poor. A frame that is not
      // measured can never complete a repetition.
      const result = tracker.update(features, nowMs, { reliable });
      smoothedKneeAngleRef.current = result.smoothedAngle;
      deepestKneeAngleRef.current = result.repMinAngle;

      // Frame-driven rep summary: remembers the deepest frame of the rep so a
      // prediction landing anywhere in the rep can judge it correctly.
      const completedRep = canonicalExercise === "squat"
        ? squatRepRef.current?.observe(features, result)
        : null;

      if (completedRep) {
        // The repetition is judged HERE, from its own deepest frame, the
        // moment it finishes - not from whatever frame the next 600ms
        // prediction happens to land on. This is what makes the form score
        // mean "how many of my reps were good" instead of "how many sampled
        // frames did the model call correct".

        // Run feedback engine on the completed rep's deepest frame to produce
        // a single coaching verdict per repetition.
        const assessment = assessForm({
          exercise: canonicalExercise,
          features: completedRep.features,
          deepestKneeAngle: completedRep.deepestAngle,
          phase: result.phase,
        });

        const feedback = feedbackEngineRef.current.update(assessment, {
          exercise: canonicalExercise,
        });

        if (feedback.announce && feedbackHandlerRef.current) {
          feedbackHandlerRef.current({
            kind: "coaching",
            prediction: feedback.label,
            message: feedback.message,
            isCorrect: feedback.severity === "correct",
            accuracy: liveAccuracyRef.current,
          });
        }
      }

        // A squat is judged from the completed movement itself. Deliver that
        // verdict now, rather than waiting for the next 600ms ML poll and a
        // network round trip that could speak after the user is standing
        // still. The ML result remains available for diagnostics/HUD, but it
        // must not delay the feedback for this completed rep.

      // Rep counting is local and frame-driven: no network, no ML dependency.
      // Mirrors are compared against the tracker's last emitted values so an
      // unchanged frame does not trigger a React render.
      if (result.setReps !== lastSetRepsRef.current) {
        const targetReps = repsRef.current;
        const completedReps = result.setJustCompleted
          ? (targetReps - lastSetRepsRef.current)
          : (result.setReps - lastSetRepsRef.current);
        lastSetRepsRef.current = result.setReps;
        setCompletedReps(result.setReps);

        // ML sequence assessment for the completed repetition: exactly one
        // submission per rep, guarded against duplicates and stale replies.
        if (sequenceAssessorRef.current) {
          const justCompleted = Math.max(completedReps, 1);
          for (let i = 0; i < justCompleted; i += 1) {
            repCounterRef.current += 1;
            sequenceAssessorRef.current.completeRep(repCounterRef.current);
          }
        }
        // A completed rep is the submission trigger for the video model:
        // the capture window enforces min frames, cooldown and no overlap.
        videoSubmitRef.current?.();

        // Push-up and plank repetitions are scored from the latest judgeable
        // model verdict, or fall back to rule-based form evaluation if the
        // network/model is offline. A repetition with no judgeable verdict is
        // excluded from the denominator instead of being counted as wrong form.
        if (canonicalExercise !== "squat" && completedReps > 0) {
          const fallbackVerdict = evaluateFormRuleBased(features);
          const repVerdict = lastModelVerdictRef.current || fallbackVerdict;
          for (let i = 0; i < completedReps; i += 1) {
            recordFormVerdict(repVerdict);
          }
        }
      }
      if (result.sets !== lastSetsRef.current) {
        lastSetsRef.current = result.sets;
        setCurrentSet(result.sets);
      }
      if (result.phase !== phaseRef.current) {
        // A new descent starts a new repetition: the previous repetition's
        // verdict must not be inherited by this one.
        if (result.phase === PHASE.DOWN) {
          lastModelVerdictRef.current = null;
        }
        phaseRef.current = result.phase;
        setPhase(result.phase);
      }

      if (result.setJustCompleted && !result.exerciseJustCompleted) {
        if (setFlashTimerRef.current) clearTimeout(setFlashTimerRef.current);
        setShowSetComplete(true);
        setFlashTimerRef.current = setTimeout(() => {
          if (mountedRef.current) setShowSetComplete(false);
        }, 2000);
      }

      if (result.exerciseJustCompleted && finishHandlerRef.current) {
        finishHandlerRef.current();
      }
    };

    const handlePrediction = async (features, reliable, reliability) => {
      const requestedAt = performance.now();
      // Claim a slot: a slow response that lands after a newer one is dropped,
      // so stale network output can never overwrite newer valid feedback.
      const seq = predictionGuardRef.current.issue();

      let label = null;
      let fromModel = false;
      let modelReport = { ok: false, label: null, status: "not_requested" };

      try {
        const response = await api.post("/api/workout/predict", features);
        if (response.data?.prediction) {
          label = response.data.prediction;
          fromModel = true;
          modelReport = {
            ok: true,
            label,
            // Only reported when the service sends it; never invented here.
            confidence: response.data?.confidence ?? null,
            probabilities: response.data?.probabilities ?? null,
            status: response.status ?? null,
          };
        } else {
          modelReport = { ok: false, label: null, status: "empty_response" };
        }
      } catch (error) {
        // Model unavailable. Coaching continues from the movement-aware
        // assessment below - it does not depend on the network.
        modelReport = {
          ok: false,
          label: null,
          status: error?.response?.status ?? "network_error",
        };
      }

      predictionInFlightRef.current = false;

      if (!mountedRef.current) return;
      if (!predictionGuardRef.current.isCurrent(seq)) return;

      // A model label is only judgeable for this exercise when it belongs to
      // the exercise AND the frame sits inside the model's training envelope.
      // Outside that envelope the model is extrapolating (a standing squat
      // pose, a locked-out push-up arm), so its answer is not a measurement.
      const labelIsJudgeable =
        fromModel &&
        Boolean(label) &&
        isLabelForExercise(label, canonicalExercise) &&
        isWithinModelSupport(features, canonicalExercise).supported;

      if (labelIsJudgeable) {
        lastModelVerdictRef.current = label;
      }

      // Show the model's label in the HUD only when it belongs to this
      // exercise, so the telemetry never contradicts the spoken cue.
      if (fromModel && label) {
        setLivePrediction(isLabelForExercise(label, canonicalExercise) ? label : null);
      }

      diagnosticsRef.current?.log({
        exercise,
        features,
        reliability,
        reliable,
        phase: phaseRef.current,
        smoothedKneeAngle: smoothedKneeAngleRef.current,
        elapsedMs: Math.round(performance.now() - requestedAt),
        model: modelReport,
        spoken: false,
        message: null,
      });
    };

    /**
     * Camera visibility is evaluated every frame, independently of the ML
     * request, so the warning appears and clears without waiting for the
     * network and without depending on a prediction landing.
     */
    const checkVisibility = (frame) => {
      const warning = visibilityWarningRef.current?.update(frame);
      if (!warning?.visible) return;
      feedbackHandlerRef.current?.({
        kind: "visibility",
        prediction: POSE_UNRELIABLE,
        message: warning.message,
        isCorrect: false,
        isReminder: warning.isReminder,
        accuracy: liveAccuracyRef.current,
      });
    };

    const detect = () => {
      // Voice-coach pause: keep the camera preview alive but stop pose/rep/ML
      // processing until the user resumes.
      if (pausedRef.current) {
        requestRef.current = requestAnimationFrame(detect);
        return;
      }
      const video = webcamRef.current?.video;
      const canvas = canvasRef.current;

      if (video && video.readyState === 4 && canvas) {
        const ctx = canvas.getContext("2d");
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;

        let results = null;
        try {
          results = detectorReadyRef.current ? detectPose(video) : null;
        } catch (error) {
          console.error("Pose tracking failed:", error);
          detectorReadyRef.current = false;
          setCameraError(
            "Pose tracking stopped unexpectedly. Restart the camera to continue.",
          );
          setCameraStatus(CAMERA_STATUS.TRACKER_ERROR);
          stopCameraStream();
          setCameraOn(false);
          return;
        }
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        const landmarks = results?.landmarks?.[0];

        if (!landmarks) {
          // Nobody (or nothing) in frame at all.
          const visibility = poseVisibilityRef.current.update({
            reliability: 0,
            hasPose: false,
            hasFeatures: false,
          });

          checkVisibility({
            reliable: false,
            reason: VISIBILITY_FAILURE_REASONS.NO_POSE,
          });

          // Person not detected: abandon any motion in progress so recovery
          // cannot complete a repetition nobody performed.
          if (visibility.isNotDetected || visibility.isPartiallyVisible) {
            trackerRef.current?.abandonMotion();
            pendingRepRef.current = null;
            squatRepRef.current?.reset();
          }

          setCameraStatus(CAMERA_STATUS.WAITING_FOR_POSE);
        } else {
          const drawingUtils = new DrawingUtils(ctx);
          drawingUtils.drawLandmarks(landmarks, {
            radius: 4,
            color: "#8B5CF6",
          });

          const features = extractExerciseFeatures(landmarks, exercise);
          const reliability = getPoseReliability(landmarks);
          const hasFeatures = Boolean(features);

          // Feed the rolling 16-frame ML window with the real MediaPipe-33
          // landmarks (x, y). Frames with non-finite values are dropped by the
          // buffer itself, never zero-filled.
          sequenceAssessorRef.current?.pushFrame(
            landmarks.map((lm) => [lm.x, lm.y]),
          );

          const visibility = poseVisibilityRef.current.update({
            reliability,
            hasPose: true,
            hasFeatures,
          });

          if (visibility.isFullyVisible) {
            setCameraStatus((current) =>
              current === CAMERA_STATUS.TRACKING
                ? current
                : CAMERA_STATUS.TRACKING,
            );
            checkVisibility({ reliable: true });
          } else {
            setCameraStatus(CAMERA_STATUS.WAITING_FOR_POSE);
            checkVisibility({
              reliable: false,
              reason: visibility.isPartiallyVisible
                ? VISIBILITY_FAILURE_REASONS.LOW_VISIBILITY
                : VISIBILITY_FAILURE_REASONS.MISSING_POINTS,
            });

            // Person not fully visible: stop all exercise analysis, abandon
            // any motion in progress, and clear stale rep data so false
            // feedback and rep counts cannot be produced from unreliable
            // landmarks.
            trackerRef.current?.abandonMotion();
            pendingRepRef.current = null;
            squatRepRef.current?.reset();
          }

          // Only analyze when the person is fully detected and visible.
          if (visibility.isFullyVisible && features && !completionSentRef.current) {
            // 1) Rep / set counting: every frame, purely local. Untouched by the
            //    warning cooldown so counters stay responsive.
            updateRepsFromFeatures(features, Date.now(), true);

            // 2) Form classification: throttled, and deliberately NOT awaited so
            //    a slow network call can never stall the camera loop.
            const now = performance.now();
            // Video-model capture: one frame per sampling interval into a
            // rolling window; submitted at rep boundaries (see below).
            if (isVideoAssessable(canonicalExercise)) {
              const dataUrl = frameSamplerRef.current?.sample(webcamRef.current?.video);
              if (dataUrl) videoWindowRef.current?.maybeSample(dataUrl, now);
            }
            if (
              activePipeline?.legacyAngleMlEnabled &&
              now - lastPredictionTimeRef.current > PREDICT_INTERVAL_MS &&
              !predictionInFlightRef.current &&
              !completionSentRef.current
            ) {
              lastPredictionTimeRef.current = now;
              predictionInFlightRef.current = true;
              handlePrediction(features, true, reliability).catch(() => {
                predictionInFlightRef.current = false;
              });
            }
          }
        }
      }

      requestRef.current = requestAnimationFrame(detect);
    };

    requestRef.current = requestAnimationFrame(detect);

    return () => {
      if (requestRef.current) cancelAnimationFrame(requestRef.current);
      // Camera stopped (or exercise changed): drop any armed warning so a new
      // session never inherits an old cooldown.
      visibilityWarningRef.current?.reset();
      poseVisibilityRef.current?.reset();
    };
    // onFormFeedback is read through feedbackHandlerRef so that a parent
    // re-render cannot tear down and re-arm the camera loop.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cameraOn, canonicalExercise]);

  const handleEndWorkout = async () => {
    // Guard against a double submit while a completion request is in flight.
    if (exerciseCompleted || completionSentRef.current || isCompleting) return;

    stopCameraStream();
    setCameraOn(false);
    setSaving(true);
    setIsCompleting(true);
    setSaveError(null);
    const completionSessionKey = workoutSessionKeyRef.current;

    const {
      totalPredictions: total,
      correctPredictions: correct,
      accuracy: sessionAccuracy,
    } = accuracyTrackerRef.current?.snapshot() ?? {
      totalPredictions: 0,
      correctPredictions: 0,
      accuracy: null,
    };

    let saved = false;

    try {
      await completeWorkout({
        workoutId,
        exercise,
        sets,
        reps,
        totalPredictions: total,
        correctPredictions: correct,
        accuracy: sessionAccuracy,
      });

      if (
        !mountedRef.current ||
        completionSessionKey !== workoutSessionKeyRef.current
      ) {
        return;
      }

      setCompletedInfo({ exercise, accuracy: sessionAccuracy });
      completionSentRef.current = true;
      saved = true;
    } catch (err) {
      console.error("Failed to complete workout:", err);
      if (
        !mountedRef.current ||
        completionSessionKey !== workoutSessionKeyRef.current
      ) {
        return;
      }
      // Backend rejected the save: do not present it as permanently completed.
      completionSentRef.current = false;
      setCameraOn(true);
      setSaveError("We could not save this session. Please retry when ready.");
    } finally {
      if (
        mountedRef.current &&
        completionSessionKey === workoutSessionKeyRef.current
      ) {
        setSaving(false);
        setIsCompleting(false);
      }
    }

    // Ending the session early is still finishing a workout: it gets the
    // announcement too - but only once the save actually succeeded. The
    // announcement runs after the saving state is cleared, so the completion
    // screen is not stuck on "Saving workout record..." while it plays.
    if (
      saved &&
      mountedRef.current &&
      completionSessionKey === workoutSessionKeyRef.current
    ) {
      await announceCompletion(sessionAccuracy);
    }
  };

  const handleRestart = () => {
    // A restart is a NEW attempt, so it gets its own session key. Reusing the
    // key of the attempt that just finished meant the announcer's
    // "already announced" guard swallowed the second completion - the user
    // restarted the session and never heard a thing.
    workoutSessionKeyRef.current = createWorkoutSessionKey(workoutId, exercise);
    accuracyTrackerRef.current = createAccuracyTracker({ exercise });
    liveAccuracyRef.current = null;
    lastModelVerdictRef.current = null;
    lastSetRepsRef.current = 0;
    lastSetsRef.current = 1;
    trackerRef.current?.reset();
    gateRef.current?.reset();
    visibilityWarningRef.current?.reset();
    poseVisibilityRef.current?.reset();
    smoothedKneeAngleRef.current = null;
    squatRepRef.current?.reset();
    predictionGuardRef.current?.invalidate();
    pendingRepRef.current = null;
    completionSentRef.current = false;
    phaseRef.current = PHASE.UP;
    setCompletedInfo(null);
    setLivePrediction(null);
    setLiveAccuracy(null);
    setCurrentSet(1);
    setCompletedReps(0);
    setPhase(PHASE.UP);
    setExerciseCompleted(false);
    setIsCompleting(false);
    setShowSetComplete(false);
    setSaveError(null);
    setCameraError(null);
    detectorReadyRef.current = false;
    setCameraStatus(CAMERA_STATUS.REQUESTING_PERMISSION);
    setCameraOn(true);
    setCameraAttempt((attempt) => attempt + 1);
  };

  const handleCameraReady = () => {
    mediaReadyRef.current = true;
    if (detectorReadyRef.current) {
      setCameraStatus(CAMERA_STATUS.WAITING_FOR_POSE);
    }
  };

  const handleCameraError = (error) => {
    console.error("Camera access failed:", error);
    setCameraError(describeCameraError(error));
    setCameraStatus(CAMERA_STATUS.CAMERA_ERROR);
    stopCameraStream();
    setCameraOn(false);
  };

  /**
   * Submit the current capture window for video assessment.
   *
   * Fire-and-forget: the camera loop, rep counting and coaching never await
   * it. The capture window guarantees a single in-flight request, a cooldown
   * and a minimum amount of temporal context.
   */
  const submitVideoAssessment = async () => {
    const capture = videoWindowRef.current;
    if (!capture || !isVideoAssessable(canonicalExercise)) return;

    const now = performance.now();
    if (!capture.isReady(now)) return;

    const frames = capture.snapshot();
    capture.markSubmitted(now);
    setVideoStatus(VIDEO_ASSESSMENT_STATUS.ANALYZING);

    try {
      const payload = await requestVideoAssessment({
        exercise: canonicalExercise,
        frameDataUrls: frames,
      });
      if (!mountedRef.current) return;
      setVideoAssessment(describeVideoAssessment(payload));
      setVideoStatus(
        payload.status === "uncertain"
          ? VIDEO_ASSESSMENT_STATUS.UNCERTAIN
          : VIDEO_ASSESSMENT_STATUS.ASSESSED,
      );
    } catch (error) {
      if (!mountedRef.current) return;
      setVideoAssessment(describeVideoError(error?.response?.status));
      setVideoStatus(VIDEO_ASSESSMENT_STATUS.ERROR);
    } finally {
      capture.markSettled();
    }
  };
  videoSubmitRef.current = submitVideoAssessment;

  const isFormCorrect =
    livePrediction != null &&
    livePrediction === CORRECT_LABEL_BY_EXERCISE[canonicalExercise];

  const isHold = canonicalExercise === "plank";

  return (
    <div className="relative mx-auto aspect-video min-h-[11rem] w-full overflow-hidden rounded-2xl border border-slate-200 bg-slate-950 shadow-lg sm:min-h-[24rem]" role="region" aria-label="Live camera workout feed with pose tracking">
      {cameraOn ? (
        <>
          <Webcam
            key={cameraAttempt}
            ref={webcamRef}
            audio={false}
            videoConstraints={videoConstraints}
            screenshotFormat="image/jpeg"
            onUserMedia={handleCameraReady}
            onUserMediaError={handleCameraError}
            className="absolute h-full w-full object-cover"
          />

          <canvas
            ref={canvasRef}
            className="absolute top-0 left-0 h-full w-full pointer-events-none"
            aria-label="Camera feed showing real-time pose tracking"
          />

          {paused && (
            <div className="absolute inset-0 z-20 flex items-center justify-center bg-slate-950/50 backdrop-blur-[1px]">
              <span className="rounded-xl border border-amber-400/40 bg-amber-950/80 px-4 py-2 font-mono text-xs font-semibold text-amber-300 sm:text-sm">
                PAUSED BY VOICE COACH
              </span>
            </div>
          )}

          {/* Live Biomechanical Telemetry Overlay */}
          <div className="absolute top-4 left-4 z-10 flex flex-wrap items-center gap-2">
            <span
              className={`flex items-center gap-2 rounded-xl px-2 py-1 sm:px-3.5 sm:py-1.5 font-mono text-xs font-semibold shadow-md backdrop-blur-md transition-colors ${
                cameraStatus !== CAMERA_STATUS.TRACKING
                  ? "border border-slate-700 bg-slate-900/80 text-slate-300"
                  : isFormCorrect
                  ? "border border-emerald-500/40 bg-emerald-950/80 text-emerald-300"
                  : "border border-rose-500/40 bg-rose-950/80 text-rose-300"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                cameraStatus !== CAMERA_STATUS.TRACKING
                    ? "bg-slate-400"
                    : isFormCorrect
                    ? "bg-emerald-400 animate-pulse"
                    : "bg-rose-400 animate-ping"
                }`}
              />
              {cameraStatus === CAMERA_STATUS.TRACKING && livePrediction
                ? livePrediction.replace(/_/g, " ").toUpperCase()
                : trackingStatusCopy(cameraStatus)}
            </span>

            <span className="rounded-xl border border-slate-700/80 bg-slate-900/80 px-2 py-1 sm:px-3 py-1.5 font-mono text-xs font-medium text-slate-200 shadow-md backdrop-blur-md">
              Score:{" "}
              <strong className="text-indigo-400" aria-live="polite">
                {liveAccuracy === null ? "--" : `${liveAccuracy}%`}
              </strong>
            </span>

            {/* Rep/Set Progress */}
            {!exerciseCompleted && (
              <span className="rounded-xl border border-indigo-500/40 bg-indigo-950/80 px-2 py-1 sm:px-3 py-1.5 font-mono text-xs font-medium text-indigo-200 shadow-md backdrop-blur-md" aria-live="polite">
                {isHold
                  ? `Hold ${completedReps}/${reps}s`
                  : `Set ${currentSet}/${sets} • Rep ${completedReps}/${reps}`}
              </span>
            )}

            {/* Movement phase */}
            {!exerciseCompleted && !isHold && (
              <span
                className={`rounded-xl border px-2 py-1 sm:px-3 py-1.5 font-mono text-xs font-semibold shadow-md backdrop-blur-md ${
                  phase === PHASE.DOWN
                    ? "border-amber-500/40 bg-amber-950/80 text-amber-300"
                    : "border-slate-700/80 bg-slate-900/80 text-slate-300"
                }`}
              >
                {phase === PHASE.DOWN ? "DESCENDING" : "RISING"}
              </span>
            )}

            {/* ML sequence assessment. Squat: binary model output. Push-up:
                honest unavailable state because the 26-joint input cannot be
                produced from MediaPipe-33. Rule-based coaching stays separate. */}
            {sequenceAssessment.status !== "IDLE" && (
              <span
                title={sequenceAssessment.message || activePipeline?.mlDisclaimer || ""}
                className={`rounded-xl border px-2 py-1 sm:px-3 py-1.5 font-mono text-xs font-medium shadow-md backdrop-blur-md ${
                  sequenceAssessment.status === "GOOD"
                    ? "border-emerald-500/40 bg-emerald-950/80 text-emerald-300"
                    : sequenceAssessment.status === "FORM_ISSUE"
                    ? "border-rose-500/40 bg-rose-950/80 text-rose-300"
                    : sequenceAssessment.status === "UNCERTAIN"
                    ? "border-amber-500/40 bg-amber-950/80 text-amber-300"
                    : "border-slate-700/80 bg-slate-900/80 text-slate-300"
                }`}
                aria-live="polite"
              >
                {sequenceAssessment.status === "ANALYZING" && "ML: ANALYZING…"}
                {sequenceAssessment.status === "GOOD" &&
                  `ML${sequenceAssessment.result?.crossDomain ? " (MP33, experimental)" : ""}: GOOD FORM${sequenceAssessment.result?.probabilityCorrect != null ? ` (raw p=${sequenceAssessment.result.probabilityCorrect.toFixed(2)})` : ""}`}
                {sequenceAssessment.status === "FORM_ISSUE" &&
                  `ML${sequenceAssessment.result?.crossDomain ? " (MP33, experimental)" : ""}: FORM ISSUE${sequenceAssessment.result?.probabilityCorrect != null ? ` (raw p=${sequenceAssessment.result.probabilityCorrect.toFixed(2)})` : ""}`}
                {sequenceAssessment.status === "UNCERTAIN" && "ML: UNCERTAIN"}
                {sequenceAssessment.status === "ERROR" && "ML: ERROR"}
                {sequenceAssessment.status === "UNAVAILABLE" &&
                  (activePipeline?.mlUnavailableLabel || "ML: UNAVAILABLE")}
              </span>
            )}

            {/* Video-model assessment (Squat/Push-up only) */}
            {isVideoAssessable(canonicalExercise) && videoStatus !== VIDEO_ASSESSMENT_STATUS.IDLE && (
              <span
                className={`rounded-xl border px-2 py-1 sm:px-3 py-1.5 font-mono text-xs font-medium shadow-md backdrop-blur-md ${
                  videoStatus === VIDEO_ASSESSMENT_STATUS.ANALYZING
                    ? "border-amber-500/40 bg-amber-950/80 text-amber-300"
                    : videoAssessment?.tone === "positive"
                    ? "border-emerald-500/40 bg-emerald-950/80 text-emerald-300"
                    : videoAssessment?.tone === "negative"
                    ? "border-rose-500/40 bg-rose-950/80 text-rose-300"
                    : "border-slate-700/80 bg-slate-900/80 text-slate-300"
                }`}
                aria-live="polite"
                title={videoAssessment?.message || ""}
              >
                {videoStatus === VIDEO_ASSESSMENT_STATUS.ANALYZING
                  ? "ANALYZING CLIP…"
                  : (videoAssessment?.title || "ASSESSMENT").toUpperCase()}
              </span>
            )}

            {/* Set Complete Flash */}
            {showSetComplete && (
              <span className="rounded-xl border border-emerald-500/40 bg-emerald-950/80 px-2 py-1 sm:px-3 py-1.5 font-mono text-xs font-bold text-emerald-300 shadow-md backdrop-blur-md animate-pulse">
                Set Complete!
              </span>
            )}
          </div>
        </>
      ) : (
        <div className="flex flex-col items-center justify-center h-full p-6 text-center bg-white text-slate-900">
          {completedInfo ? (
            <div className="space-y-4 max-w-md animate-in fade-in slide-in-from-bottom-4 duration-500">
              <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600 border border-emerald-200">
                <CheckCircle2 className="h-8 w-8" />
              </div>

              <div>
                <h3 className="text-2xl font-extrabold text-slate-900">
                  {exerciseCompleted
                    ? "Exercise Complete!"
                    : "Workout Session Logged!"}
                </h3>
                <p className="mt-1 text-sm text-slate-600">
                  Great effort on your{" "}
                  <span className="capitalize font-bold text-indigo-600">
                    {completedInfo.exercise}
                  </span>{" "}
                  routine.
                </p>
                {completedInfo.accuracy !== null &&
                  completedInfo.accuracy !== undefined && (
                    <div className="mt-3 inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-4 py-1 text-sm font-semibold text-emerald-700">
                      <span>Session Accuracy: {completedInfo.accuracy}%</span>
                    </div>
                  )}
                {exerciseCompleted && nextWorkout && (
                  <p className="mt-2 text-xs font-medium text-indigo-600 animate-pulse">
                    Moving to next exercise...
                  </p>
                )}
                {exerciseCompleted && !nextWorkout && (
                  <p className="mt-2 text-xs font-medium text-emerald-600">
                    All exercises complete! Redirecting to Dashboard...
                  </p>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
                <button
                  onClick={() => navigate("/Dashboard")}
                  className="cursor-pointer rounded-xl bg-slate-900 px-5 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-slate-800"
                >
                  View Dashboard
                </button>
                <button
                  onClick={() => navigate("/WorkoutPlan")}
                  className="cursor-pointer rounded-xl border border-slate-200 bg-white px-5 py-2.5 text-xs font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50"
                >
                  Workout Plan
                </button>
                <button
                  onClick={handleRestart}
                  className="cursor-pointer rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-medium text-slate-600 transition hover:bg-slate-100"
                >
                  Restart Session
                </button>
              </div>
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center">
              <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-rose-50 text-rose-600 border border-rose-200">
                <VideoOff className="h-6 w-6" />
              </div>
              {saving ? (
                <p className="mt-4 text-sm font-medium text-slate-600">
                  Saving workout record...
                </p>
              ) : cameraError ? (
                <>
                  <p role="alert" className="mt-4 max-w-sm text-sm font-medium text-slate-600">
                    {cameraError}
                  </p>
                  <button
                    onClick={handleRestart}
                    className="mt-6 inline-flex cursor-pointer items-center gap-2 rounded-xl bg-indigo-600 px-6 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700"
                  >
                    <RefreshCw className="h-4 w-4" />
                    Try Camera Again
                  </button>
                </>
              ) : saveError ? (
                <>
                  <p role="alert" className="mt-4 max-w-sm text-sm font-medium text-rose-700">
                    {saveError}
                  </p>
                  <button
                    onClick={handleEndWorkout}
                    className="mt-6 cursor-pointer rounded-xl bg-indigo-600 px-6 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700"
                  >
                    Retry Save
                  </button>
                </>
              ) : (
                <button
                  onClick={handleRestart}
                  className="mt-6 cursor-pointer rounded-xl bg-indigo-600 px-6 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700"
                >
                  Restart Camera Feed
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {cameraOn && (
        <button
          onClick={handleEndWorkout}
          className="absolute bottom-4 right-4 cursor-pointer rounded-xl bg-rose-600 px-5 py-2.5 text-xs font-semibold text-white shadow-lg transition-all hover:bg-rose-700 active:scale-[0.98] sm:bottom-6 sm:right-6"
        >
          Complete Session
        </button>
      )}
    </div>
  );
};

export default Camerafeed;
