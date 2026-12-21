import { useCallback, useEffect, useRef, useState } from "react";
import { Room, RoomEvent, Track } from "livekit-client";
import {
  AlertCircle,
  Bot,
  Loader2,
  Mic,
  MicOff,
  PhoneOff,
  Radio,
  User,
  Volume2,
} from "lucide-react";
import api from "../../api/axios";
import {
  AGENT_STATE,
  VOICE_STATUS,
  appendTranscriptEntry,
  autoStartDecision,
  canStartVoiceSession,
  describeVoiceError,
  normalizeAgentState,
  parseWorkoutControl,
} from "../../voice/livekitVoice";
import {
  queryMicrophonePermission,
  readAutoStart,
  writeAutoStart,
} from "../../voice/voicePreferences";

const STATUS_LABEL = {
  [VOICE_STATUS.IDLE]: "Not connected",
  [VOICE_STATUS.REQUESTING_TOKEN]: "Authorising…",
  [VOICE_STATUS.CONNECTING]: "Connecting…",
  [VOICE_STATUS.CONNECTED]: "Connected",
  [VOICE_STATUS.RECONNECTING]: "Reconnecting…",
  [VOICE_STATUS.DISCONNECTED]: "Disconnected",
  [VOICE_STATUS.ERROR]: "Connection failed",
};

const AGENT_STATE_LABEL = {
  [AGENT_STATE.LISTENING]: "Listening",
  [AGENT_STATE.THINKING]: "Thinking",
  [AGENT_STATE.SPEAKING]: "Speaking",
};

const isLive = (status) =>
  [VOICE_STATUS.CONNECTED, VOICE_STATUS.RECONNECTING].includes(status);

const VoiceCoachLive = ({ workoutId = null, onControl, paused = false }) => {
  const [status, setStatus] = useState(VOICE_STATUS.IDLE);
  const [error, setError] = useState("");
  const [muted, setMuted] = useState(false);
  const [agentState, setAgentState] = useState(null);
  const [transcript, setTranscript] = useState([]);
  const [autoStartEnabled, setAutoStartEnabled] = useState(() => readAutoStart());
  const [permissionExplanation, setPermissionExplanation] = useState(false);
  const [playbackBlocked, setPlaybackBlocked] = useState(false);

  const roomRef = useRef(null);
  const startingRef = useRef(false);
  const startVoiceRef = useRef(null);
  const audioContainerRef = useRef(null);
  const onControlRef = useRef(onControl);
  onControlRef.current = onControl;

  const teardown = useCallback(async () => {
    const room = roomRef.current;
    roomRef.current = null;
    if (room) {
      try {
        await room.localParticipant?.setMicrophoneEnabled(false);
      } catch {
        // Releasing a denied/closed mic must never block cleanup.
      }
      room.disconnect();
    }
    if (audioContainerRef.current) audioContainerRef.current.innerHTML = "";
    setMuted(false);
    setAgentState(null);
    setPlaybackBlocked(false);
  }, []);

  useEffect(() => {
    return () => {
      void teardown();
    };
  }, [teardown]);

  const startVoice = async () => {
    if (!canStartVoiceSession({
      status,
      hasRoom: Boolean(roomRef.current),
      starting: startingRef.current,
    })) return;
    startingRef.current = true;
    setError("");
    setTranscript([]);
    setStatus(VOICE_STATUS.REQUESTING_TOKEN);

    try {
      const response = await api.post(
        "/api/voice/token",
        workoutId ? { workoutId } : {},
        { timeout: 10000 }
      );
      const { token, url } = response.data || {};
      if (!token || !url) throw new Error("invalid token response");

      setStatus(VOICE_STATUS.CONNECTING);
      const room = new Room({ adaptiveStream: true, dynacast: true });
      roomRef.current = room;

      room
        .on(RoomEvent.TrackSubscribed, (track) => {
          if (track.kind !== Track.Kind.Audio) return;
          const element = track.attach();
          element.autoplay = true;
          audioContainerRef.current?.appendChild(element);
        })
        .on(RoomEvent.TrackUnsubscribed, (track) => {
          track.detach().forEach((element) => element.remove());
        })
        .on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
          const agentSpeaking = speakers.some((participant) => participant.isAgent);
          setAgentState((previous) => {
            if (agentSpeaking) return AGENT_STATE.SPEAKING;
            return previous === AGENT_STATE.SPEAKING ? AGENT_STATE.LISTENING : previous;
          });
        })
        .on(RoomEvent.ParticipantAttributesChanged, (changed, participant) => {
          if (!participant?.isAgent) return;
          const next = normalizeAgentState(
            changed?.["lk.agent.state"] ?? participant.attributes?.["lk.agent.state"]
          );
          if (next) setAgentState(next);
        })
        .on(RoomEvent.DataReceived, (payload) => {
          const control = parseWorkoutControl(payload);
          if (control) onControlRef.current?.(control);
        })
        .on(RoomEvent.ParticipantDisconnected, (participant) => {
          if (!participant?.isAgent) return;
          setError("The SIFRA voice agent disconnected.");
          setStatus(VOICE_STATUS.DISCONNECTED);
          void teardown();
        })
        .on(RoomEvent.Reconnecting, () => setStatus(VOICE_STATUS.RECONNECTING))
        .on(RoomEvent.Reconnected, () => setStatus(VOICE_STATUS.CONNECTED))
        .on(RoomEvent.AudioPlaybackStatusChanged, () => {
          setPlaybackBlocked(!room.canPlaybackAudio);
        })
        .on(RoomEvent.Disconnected, () => {
          setStatus(VOICE_STATUS.DISCONNECTED);
          setAgentState(null);
        });

      room.registerTextStreamHandler("lk.transcription", (reader, info) => {
        reader
          .readAll()
          .then((text) => {
            const attributes = reader.info?.attributes || {};
            setTranscript((previous) =>
              appendTranscriptEntry(previous, {
                identity: info.identity,
                text,
                final: attributes["lk.transcription_final"] === "true",
                segmentId: attributes["lk.segment_id"] || null,
                streamId: reader.info?.id || null,
              })
            );
          })
          .catch(() => {});
      });

      await room.connect(url, token);
      await room.localParticipant.setMicrophoneEnabled(true);

      setMuted(false);
      setPlaybackBlocked(!room.canPlaybackAudio);
      setStatus(VOICE_STATUS.CONNECTED);
    } catch (connectError) {
      setError(describeVoiceError(connectError));
      setStatus(VOICE_STATUS.ERROR);
      await teardown();
    } finally {
      startingRef.current = false;
    }
  };

  startVoiceRef.current = startVoice;

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!autoStartEnabled) {
        setPermissionExplanation(false);
        return;
      }
      const permission = await queryMicrophonePermission();
      if (cancelled) return;
      const decision = autoStartDecision({
        enabled: autoStartEnabled,
        permission,
        hasRoom: Boolean(roomRef.current),
        status,
      });
      if (decision === "start") startVoiceRef.current?.();
      else if (decision === "explain") setPermissionExplanation(true);
      else if (decision === "blocked") {
        setError(
          "Microphone access is blocked. Enable it in your browser settings to use the voice coach; your camera workout still works."
        );
      }
    })();
    return () => {
      cancelled = true;
    };
    // Re-run only when the saved preference changes. Status changes must not
    // reconnect a session the user ended.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStartEnabled]);

  const toggleAutoStart = () => {
    const next = !autoStartEnabled;
    setAutoStartEnabled(next);
    writeAutoStart(next);
    if (!next) setPermissionExplanation(false);
  };

  const enableAudio = async () => {
    const room = roomRef.current;
    if (!room) return;
    try {
      await room.startAudio();
      setPlaybackBlocked(!room.canPlaybackAudio);
    } catch {
      setPlaybackBlocked(true);
    }
  };

  const toggleMute = async () => {
    const room = roomRef.current;
    if (!room) return;
    const nextMuted = !muted;
    try {
      await room.localParticipant.setMicrophoneEnabled(!nextMuted);
      setMuted(nextMuted);
    } catch (muteError) {
      setError(describeVoiceError(muteError));
    }
  };

  const stopVoice = async () => {
    await teardown();
    setStatus(VOICE_STATUS.DISCONNECTED);
  };

  const live = isLive(status);
  const busy = [VOICE_STATUS.REQUESTING_TOKEN, VOICE_STATUS.CONNECTING].includes(status);
  const agentLabel = AGENT_STATE_LABEL[agentState] || (live ? "Listening" : "Idle");

  return (
    <div className="sifra-card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
            <Radio className={`h-5 w-5 ${live ? "animate-pulse" : ""}`} />
          </div>
          <div>
            <h2 className="text-lg font-bold text-slate-900">Live Voice Coach</h2>
            <p className="text-xs text-slate-500">
              Talk to SIFRA in real time about your workout.
            </p>
          </div>
        </div>

        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${
            live
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : status === VOICE_STATUS.ERROR
              ? "border-rose-200 bg-rose-50 text-rose-700"
              : "border-slate-200 bg-slate-50 text-slate-600"
          }`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              live ? "bg-emerald-500" : status === VOICE_STATUS.ERROR ? "bg-rose-500" : "bg-slate-400"
            }`}
          />
          {STATUS_LABEL[status]}
        </span>
      </div>

      {error && (
        <div role="alert" className="mt-4 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {permissionExplanation && !live && (
        <div className="mt-4 rounded-xl border border-indigo-200 bg-indigo-50 p-3 text-xs text-indigo-800">
          <p className="text-sm font-semibold">SIFRA can talk with you during this workout.</p>
          <p className="mt-1">
            The microphone is used only for this voice session. Your camera workout keeps
            working if you decline.
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => {
                setPermissionExplanation(false);
                void startVoice();
              }}
              className="cursor-pointer rounded-lg bg-indigo-600 px-3 py-1.5 font-semibold text-white transition hover:bg-indigo-700"
            >
              Allow microphone &amp; start
            </button>
            <button
              type="button"
              onClick={() => {
                setPermissionExplanation(false);
                setAutoStartEnabled(false);
                writeAutoStart(false);
              }}
              className="cursor-pointer rounded-lg border border-indigo-200 bg-white px-3 py-1.5 font-semibold text-indigo-700 transition hover:bg-indigo-100"
            >
              Not now
            </button>
          </div>
        </div>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-2">
        {!live ? (
          <button
            type="button"
            onClick={startVoice}
            disabled={busy}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm shadow-indigo-600/20 transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mic className="h-4 w-4" />}
            {busy ? "Starting…" : "Start Voice Coach"}
          </button>
        ) : (
          <>
            <span className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-700">
              {agentState === AGENT_STATE.SPEAKING ? (
                <Volume2 className="h-3.5 w-3.5 animate-pulse" />
              ) : agentState === AGENT_STATE.THINKING ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Bot className="h-3.5 w-3.5" />
              )}
              SIFRA: {agentLabel}
            </span>

            {paused && (
              <span className="inline-flex items-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-700">
                Workout paused
              </span>
            )}

            <button
              type="button"
              onClick={toggleMute}
              className={`inline-flex cursor-pointer items-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-semibold transition ${
                muted
                  ? "border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
              }`}
            >
              {muted ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
              {muted ? "Unmute" : "Mute"}
            </button>

            <button
              type="button"
              onClick={stopVoice}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
            >
              <PhoneOff className="h-3.5 w-3.5" />
              End Voice
            </button>

            {playbackBlocked && (
              <button
                type="button"
                onClick={enableAudio}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs font-semibold text-amber-800 transition hover:bg-amber-100"
              >
                <Volume2 className="h-3.5 w-3.5" />
                Tap to enable audio
              </button>
            )}
          </>
        )}
      </div>

      {!live && (
        <p className="mt-2 text-xs text-slate-500">
          Microphone access is requested only after you press Start Voice Coach.
        </p>
      )}

      <label className="mt-3 flex items-center gap-2 text-xs font-medium text-slate-600">
        <input
          type="checkbox"
          checked={autoStartEnabled}
          onChange={toggleAutoStart}
          className="h-4 w-4 accent-indigo-600"
        />
        Auto-start voice when I open a workout
      </label>

      {transcript.length > 0 && (
        <div className="mt-4 max-h-56 space-y-2 overflow-y-auto rounded-xl border border-slate-100 bg-slate-50/60 p-3">
          {transcript.map((entry) => (
            <div key={entry.id} className="flex items-start gap-2 text-sm">
              <span
                className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${
                  entry.isAgent ? "bg-indigo-100 text-indigo-700" : "bg-slate-200 text-slate-600"
                }`}
              >
                {entry.isAgent ? <Bot className="h-3.5 w-3.5" /> : <User className="h-3.5 w-3.5" />}
              </span>
              <p className="leading-relaxed text-slate-700">
                <span className="font-semibold text-slate-900">
                  {entry.isAgent ? "SIFRA" : "You"}:
                </span>{" "}
                {entry.text}
              </p>
            </div>
          ))}
        </div>
      )}

      <div ref={audioContainerRef} className="hidden" aria-hidden="true" />
    </div>
  );
};

export default VoiceCoachLive;
