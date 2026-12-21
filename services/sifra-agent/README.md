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
