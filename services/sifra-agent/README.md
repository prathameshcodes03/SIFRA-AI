# SIFRA Agent

Python voice coach for SIFRA AI. Stage 1 is the text-level coach foundation;
Stage 2A runs it as a LiveKit voice agent and Stage 2B connects it to the SIFRA
application through Express and an MCP tool bridge.

## What is implemented
- Stage 1: validated settings, provider interfaces + factories, code-owned
  12-stage workout state machine, session context, deterministic fitness safety,
  typed tool registry, response policy, SIFRA persona and JSON logging.
- Stage 2A: LiveKit `AgentServer` worker, `JobContext` room lifecycle,
  `AgentSession` with Silero VAD, Vaaya STT/LLM/TTS, optional ElevenLabs TTS,
  and a bridge that keeps Stage 1 safety/state/policy authoritative.
- Stage 2B: Express-issued LiveKit tokens, per-session agent grants delivered in
  dispatch metadata, a real MCP stdio server exposing the SIFRA backend as
  read-only tools, and room-level workout controls (pause/resume/end).

## Voice session flow
1. The React app calls `POST /api/voice/token` on Express with the user's cookie.
2. Express validates the user (and optional workout ownership), signs a
   short-lived LiveKit participant token, and embeds a 15-minute scoped SIFRA
   agent JWT in the agent-dispatch metadata (never room-visible).
3. The worker reads that metadata, starts the MCP server with the token, and
   joins the room.
4. MCP tools call the Express API as the same user. Pause/resume/end are local
   agent tools that publish `sifra.control` data messages to the workout screen.

## MCP tools
`get_workout_plan`, `get_workout_status`, `get_current_exercise`,
`get_workout_stats`, `get_workout_history`, `get_latest_form_assessment`.
They are read-only, argument-validated and never touch the database directly.
`reps_target` is a plan target, not a live completed-rep count.

## Voice experience
- One Live Voice Coach card owns the voice UI (status, mic mute, transcript,
  pause/resume/end, disconnect); the old duplicate cue-voice card was removed.
- Auto-start: saved locally, defaults on, and connects automatically only when
  the browser has already granted microphone permission. First-time permission
  shows an explanation with an explicit button; denial leaves the camera
  workout fully usable. Manual Start, mute and disconnect remain available.
- Greeting: the agent itself invokes `get_workout_plan`, `get_current_exercise`
  and (when a workout is linked) `get_workout_status` before speaking, then says
  one deterministic greeting. It uses the authenticated first name when
  available, mentions the real first exercise/sets/reps, reports active
  workouts, and states honestly when no plan exists or retrieval failed. The
  frontend never generates a greeting.
- The MCP bridge and agent JWT are read-only. SIFRA may discuss a plan but
  cannot save one; the Workout Plan screen owns writes.
- Completion is conversational: `get_workout_status` must confirm the stored
  workout before SIFRA congratulates, using stored sets/reps and reporting
  partial completion honestly. It is not automatic frontend detection.
- Personality: energetic, playful, cheeky, lightly flirtatious when
  appropriate, never sexual or shaming; a serious coaching tone is honoured.
- General conversation is supported. Current date/time comes from the
  `get_current_time` tool using `USER_TIMEZONE` (default `Asia/Kolkata`), never
  from model memory.
- Transcript entries are keyed by participant + `lk.segment_id`; partial text
  is replaced by the final text and duplicate finals are collapsed, while
  genuinely repeated utterances are preserved.
- Usage: LiveKit `metrics_collected` events feed a per-session summary logged
  as `voice_usage_summary` (LLM prompt/completion/reasoning/total tokens, STT
  audio seconds, TTS characters/audio seconds). When the provider reports no
  token metadata the summary says so. No transcripts or request content are
  logged for usage.

## Setup
```bash
cd services/sifra-agent
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env    # fill credentials locally; never commit .env
```

## Configuration
| Variable | Purpose |
| --- | --- |
| `VAAYA_API_KEY` | Vaaya key (`Vaaya_API_KEY` is also accepted). |
| `VAAYA_LLM_MODEL` / `VAAYA_STT_MODEL` / `VAAYA_TTS_MODEL` | Defaults: `vaaya/free`. |
| `VAAYA_TTS_VOICE` | TTS voice name (default `alloy`). |
| `VAAYA_LLM_BASE_URL` | Default `https://vaaya.ai/api/llm/v1`. |
| `STT_PROVIDER` / `LLM_PROVIDER` / `TTS_PROVIDER` | `vaaya`, or `elevenlabs` for TTS. |
| `LIVEKIT_URL` / `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | LiveKit Cloud project. |
| `LIVEKIT_AGENT_NAME` | Dispatch name, default `sifra-voice-coach`. |
| `SIFRA_BACKEND_URL` | Express base URL used by MCP tools (default `http://127.0.0.1:3000`). |
| `USER_TIMEZONE` | IANA zone for trusted date/time answers (default `Asia/Kolkata`). |

Get a Vaaya key at <https://vaaya.ai/api-keys>. The free tier uses
`vaaya/free`: 200,000 LLM tokens/day (after the one-time GitHub check),
30 minutes of STT audio/day (Whisper Large v3 Turbo) and 5,000 TTS
characters/day (Kokoro 82M). No paid fallback is ever selected automatically.

## Run
```bash
# Automated tests (mocked, no network)
pytest -q

# Stage 1 health check (no voice)
python -m app.main

# Voice worker, development mode
python -m app.voice.worker dev

# Voice worker, production mode (used by the Docker image)
python -m app.voice.worker start
```

## Deployment
The worker is a long-running websocket client, not a web app, so it cannot be
deployed as a Render static/web service. Two supported paths:

1. **LiveKit Cloud agent hosting** with the LiveKit CLI (`lk agent deploy`).
   Check the current plan/limits in the LiveKit Cloud dashboard first.
2. **Container host** (any always-on host): build and run the included
   `Dockerfile`, injecting `LIVEKIT_*`, `VAAYA_API_KEY`, provider selection and
   `SIFRA_BACKEND_URL` as environment secrets.

No 24/7 free hosting is guaranteed; free tiers often sleep. The worker
registers with LiveKit Cloud once started, and dispatch happens per room.

## Troubleshooting
- **401 invalid key** – set `VAAYA_API_KEY` (or `Vaaya_API_KEY`) and restart.
- **402 / credits exhausted** – the free allowance is used up. Check
  <https://vaaya.ai/balance>, wait for the daily reset, or use
  `TTS_PROVIDER=elevenlabs`. No paid model is selected automatically.
- **429 rate limit** – wait for the `Retry-After` window.
- **Empty LLM replies** – `vaaya/free` is a reasoning model; keep
  `LLM_MAX_TOKENS` at 512 or higher. The agent falls back to a short re-ask.
- **Voice token 503** – Express is missing `LIVEKIT_URL`, `LIVEKIT_API_KEY` or
  `LIVEKIT_API_SECRET`.
- **Workout tools say "no voice-session token"** – start the voice coach from
  the app so Express can dispatch the agent with a grant.

## ElevenLabs alternative
Set `TTS_PROVIDER=elevenlabs` and fill `ELEVENLABS_API_KEY` /
`ELEVENLABS_TTS_VOICE_ID` (`ELEVENLABS_VOICE_ID` is accepted as an alias).
Vaaya remains the default for STT and LLM.

## Sarvam status
Sarvam is **deprecated**. Its Stage 1 text-level provider classes remain for
backward compatibility, but the voice worker no longer imports or calls Sarvam.
