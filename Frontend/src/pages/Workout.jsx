import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams, useNavigate } from "react-router-dom";
import Footer from "../components/Footer";
import AppShell from "../components/Dashboard/AppShell";
import SquatCameraFeed from "../components/Workout/SquatCameraFeed";
import PushupCameraFeed from "../components/Workout/PushupCameraFeed";
import VoiceFeedback from "../components/Workout/VoiceFeedback";
import VoiceCoachLive from "../components/Workout/VoiceCoachLive";
import { useWorkout } from "../Context/WorkoutContext";
import { findNextSessionExercise } from "../exercises/workoutPlan";
import useVoiceCoach from "../hooks/useVoiceCoach";
import { announceWorkoutCompletion } from "../voice/completionVoice";
import { applyWorkoutControl } from "../voice/livekitVoice";
import { Dumbbell, ArrowLeft, Layers, Sparkles } from "lucide-react";

const Workout = () => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { activeWorkout, workouts } = useWorkout();

  // Live tracking is supported for squat and push-up. The exercise must be one
  // of the active product exercises; no unsupported exercise is faked.
  const VALID_EXERCISES = ["squat", "pushup"];

  const rawExercise = (searchParams.get("exercise") || activeWorkout?.exercise || "").toLowerCase();
  const exercise = VALID_EXERCISES.includes(rawExercise) ? rawExercise : "";
  const workoutId = searchParams.get("workoutId") || activeWorkout?.id || null;
  const rawSets = Number(searchParams.get("sets") || activeWorkout?.sets || 3);
  const rawReps = Number(searchParams.get("reps") || activeWorkout?.reps || 10);
  const sets = Number.isFinite(rawSets) && rawSets > 0 ? Math.floor(rawSets) : 0;
  const reps = Number.isFinite(rawReps) && rawReps > 0 ? Math.floor(rawReps) : 0;

  const isInvalid = !exercise || sets <= 0 || reps <= 0;

  /**
   * The next exercise of THIS session, or null when the session is done.
   *
   * Only an exercise added today continues the session. An exercise that has
   * been sitting in the plan since last week is still in the queue, but it
   * must not hijack the flow.
   */
  const nextWorkout = useMemo(
    () => findNextSessionExercise(workouts, workoutId),
    [workouts, workoutId]
  );

  const {
    currentMessage,
    isSpeaking,
    isLoading,
    isMuted,
    setIsMuted,
    speak,
    stop,
    setCurrentMessage,
  } = useVoiceCoach({ initialMessage: "" });

  // Voice-coach commands arrive over the LiveKit data channel. They pause the
  // camera/rep loop and can end the session, but never restart it silently.
  const [voiceControl, setVoiceControl] = useState({ paused: false, ended: false });

  const handleVoiceControl = useCallback((control) => {
    setVoiceControl((previous) => applyWorkoutControl(previous, control));
  }, []);

  const handleVoiceActive = useCallback(
    (active) => {
      // The LiveKit coach and the older cue voice must not talk over each other.
      if (active) stop();
    },
    [stop]
  );

  useEffect(() => {
    // The coach must wait for a real, completed movement. Generic starting
    // tips looked like two simultaneous AI verdicts even while the user was
    // standing still.
    setCurrentMessage("");
  }, [exercise, setCurrentMessage]);

  const handleReplay = () => {
    speak(currentMessage, { force: true });
  };

  const handleToggleMute = () => {
    if (!isMuted) {
      stop();
    }
    setIsMuted((prev) => !prev);
  };

  const handleFormFeedback = (feedback) => {
    if (feedback?.message) {
      speak(feedback.message);
    }
  };

  /**
   * The ENTIRE workout finished (Camerafeed only calls this after the backend
   * confirms completion of the final exercise).
   *
   * `isMuted` is the existing voice-coach preference - if the user turned voice
   * off, nothing is spoken, but the message is still shown on screen and can
   * still be replayed from the Voice Coach card's "Replay Cue" button.
   */
  const handleWorkoutComplete = ({ workoutKey }) =>
    announceWorkoutCompletion({
      workoutKey,
      muted: isMuted,
      onMessage: setCurrentMessage,
    });

  if (isInvalid) {
    return (
      <AppShell footer={<Footer />}>
        <a href="#dashboard-main" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-indigo-600 focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white">
          Skip to main content
        </a>
        <div className="mx-auto w-full max-w-4xl">
          <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-center">
            <h2 className="text-lg font-bold text-rose-700">Invalid workout configuration</h2>
            <p className="mt-2 text-sm text-rose-600">
              The exercise, sets, or reps provided are not supported. Please choose a valid
              exercise (Squat or Push-up) and positive set/rep counts.
            </p>
            <button
              onClick={() => navigate("/WorkoutPlan")}
              className="mt-4 inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700"
            >
              Go to Workout Plan
            </button>
          </div>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell footer={<Footer />}>
      <a href="#dashboard-main" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-indigo-600 focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white">
        Skip to main content
      </a>
      <div className="mx-auto w-full max-w-4xl space-y-4">
        {/* Active Exercise Header Card */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <Dumbbell className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold capitalize text-slate-900 sm:text-lg">
                  {exercise === "pushup" ? "Push-up" : exercise}
                </h2>
                <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 border border-emerald-200">
                  Live Session Active
                </span>
              </div>
              <p className="text-xs text-slate-500">
                Target: <strong>{sets} Sets</strong> • <strong>{reps} Reps</strong>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={() => navigate("/WorkoutPlan")}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-100"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span>Change Plan</span>
            </button>
          </div>
        </div>

        {/* Voice-coach control banner */}
        {(voiceControl.paused || voiceControl.ended) && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800"
          >
            <span>
              {voiceControl.ended
                ? "The voice coach ended this session."
                : "Workout paused by the voice coach."}
            </span>
            {voiceControl.ended ? (
              <button
                onClick={() => navigate("/WorkoutPlan")}
                className="cursor-pointer rounded-xl border border-amber-300 bg-white px-3.5 py-2 text-xs font-semibold text-amber-800 transition hover:bg-amber-100"
              >
                Back to Plan
              </button>
            ) : (
              <button
                onClick={() => setVoiceControl((previous) => ({ ...previous, paused: false }))}
                className="cursor-pointer rounded-xl border border-amber-300 bg-white px-3.5 py-2 text-xs font-semibold text-amber-800 transition hover:bg-amber-100"
              >
                Resume Workout
              </button>
            )}
          </div>
        )}

        {/* Exercise-specific Live Camera Viewport. Only one is mounted, so a
            single webcam stream exists at a time. */}
        {exercise === "pushup" ? (
          <PushupCameraFeed
            exercise={exercise}
            workoutId={workoutId}
            sets={sets}
            reps={reps}
            paused={voiceControl.paused || voiceControl.ended}
            onFormFeedback={handleFormFeedback}
            onWorkoutComplete={handleWorkoutComplete}
            nextWorkout={nextWorkout}
          />
        ) : (
          <SquatCameraFeed
            exercise={exercise}
            workoutId={workoutId}
            sets={sets}
            reps={reps}
            paused={voiceControl.paused || voiceControl.ended}
            onFormFeedback={handleFormFeedback}
            onWorkoutComplete={handleWorkoutComplete}
            nextWorkout={nextWorkout}
          />
        )}

        {/* Real-Time Voice Coach HUD Card */}
        <VoiceFeedback
          message={currentMessage}
          isSpeaking={isSpeaking}
          isLoading={isLoading}
          isMuted={isMuted}
          onToggleMute={handleToggleMute}
          onReplay={handleReplay}
        />

        {/* Live conversational coach (LiveKit + Vaaya) */}
        <VoiceCoachLive
          workoutId={workoutId}
          onControl={handleVoiceControl}
          onActiveChange={handleVoiceActive}
        />
      </div>
    </AppShell>
  );
};

export default Workout;




