"""SIFRA LiveKit voice worker entrypoint.

Run locally from ``services/sifra-agent``::

    .venv/bin/python -m app.voice.worker dev

Provider selection comes from the environment (``STT_PROVIDER``,
``LLM_PROVIDER``, ``TTS_PROVIDER``). Credentials are read from ``.env`` or the
process environment and are never logged.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Read the service-local .env for local development; real env vars win.
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)

from livekit.agents import (  # noqa: E402
    APIConnectOptions,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    cli,
)
from livekit.agents.llm.mcp import MCPServerStdio  # noqa: E402
from livekit.agents.voice import room_io  # noqa: E402
from livekit.agents.voice.agent_session import SessionConnectOptions  # noqa: E402

from app.config.settings import MissingSettingError, Settings  # noqa: E402
from app.mcp.dispatch import parse_dispatch_metadata  # noqa: E402
from app.providers.base import ProviderUnavailable  # noqa: E402
from app.utils.logging import get_logger, log_event  # noqa: E402
from app.voice.agent import SifraCoachAgent, make_text_input_handler  # noqa: E402
from app.voice.bridge import VoiceCoachBridge  # noqa: E402
from app.voice.errors import classify_provider_error  # noqa: E402
from app.voice.usage import SessionUsage  # noqa: E402
from app.voice.providers import (  # noqa: E402
    build_silero_vad,
    build_voice_providers,
    voice_providers_available,
)

logger = get_logger(__name__)
SERVICE_ROOT = Path(__file__).resolve().parents[2]

SESSION_CONNECT_OPTIONS = SessionConnectOptions(
    stt_conn_options=APIConnectOptions(max_retry=1, retry_interval=1.0, timeout=15.0),
    llm_conn_options=APIConnectOptions(max_retry=1, retry_interval=1.0, timeout=30.0,
                                      liveness_timeout=10.0),
    tts_conn_options=APIConnectOptions(max_retry=1, retry_interval=1.0, timeout=30.0,
                                      liveness_timeout=10.0),
    max_unrecoverable_errors=2,
)


def _log_provider_error(event) -> None:
    info = classify_provider_error(event.error)
    log_event(logger, "voice_provider_error", level=logging.ERROR,
              code=info.code, retryable=info.retryable,
              retry_after_s=info.retry_after_s, detail=info.message)


def _log_session_close(event, usage: SessionUsage | None = None) -> None:
    log_event(logger, "voice_session_close", reason=str(event.reason),
              had_error=event.error is not None)
    if usage is not None:
        log_event(logger, "voice_usage_summary", **usage.summary())


def prewarm(proc: JobProcess) -> None:
    """Load the local VAD once per worker process instead of once per job."""
    proc.userdata["vad"] = build_silero_vad()


async def sifra_session(ctx: JobContext) -> None:
    """One LiveKit job: connect the room and run a SIFRA coaching session."""
    settings = Settings.from_env()
    log_event(logger, "voice_session_start", room=ctx.room.name,
              voice_providers=voice_providers_available(settings),
              **settings.public_summary())

    try:
        providers = build_voice_providers(
            settings,
            include_vad=False,
            vad_instance=ctx.proc.userdata.get("vad"),
        )
    except (MissingSettingError, ProviderUnavailable) as exc:
        log_event(logger, "voice_provider_config_error", level=logging.ERROR,
                  detail=str(exc))
        raise
    bridge = VoiceCoachBridge(session_id=ctx.room.name or ctx.job.id, settings=settings)
    grant = parse_dispatch_metadata(getattr(ctx.job, "metadata", "") or "")
    if grant:
        log_event(logger, "voice_session_grant", **grant.public_summary())
        if grant.workout_id:
            bridge.context.update(workout_id=grant.workout_id)
    else:
        log_event(logger, "voice_session_no_grant", level=logging.WARNING,
                  detail="No backend grant in dispatch metadata; workout data tools are unavailable.")

    mcp_servers = []
    if grant:
        mcp_servers.append(
            MCPServerStdio(
                command=sys.executable,
                args=["-m", "app.mcp.server"],
                env={
                    **os.environ,
                    "SIFRA_BACKEND_URL": settings.backend_url,
                    "SIFRA_AGENT_TOKEN": grant.agent_token,
                    "SIFRA_WORKOUT_ID": grant.workout_id or "",
                },
                cwd=str(SERVICE_ROOT),
                client_session_timeout_seconds=10,
            )
        )

    async def send_control(message: dict) -> None:
        await ctx.room.local_participant.publish_data(
            json.dumps(message).encode("utf-8"),
            reliable=True,
            topic="sifra.control",
        )

    agent = SifraCoachAgent(bridge, control_sender=send_control,
                            workout_tools_available=bool(grant),
                            user_first_name=grant.first_name if grant else None)

    session = AgentSession(
        stt=providers.stt,
        llm=providers.llm,
        tts=providers.tts,
        vad=providers.vad,
        conn_options=SESSION_CONNECT_OPTIONS,
        mcp_servers=mcp_servers,
        turn_handling={
            "turn_detection": "vad",
            "endpointing": {"min_delay": 0.4, "max_delay": 2.5},
        },
    )
    session.on("error", _log_provider_error)
    usage = SessionUsage()
    session.on("metrics_collected", lambda event: usage.record(event.metrics))
    session.on("close", lambda event: _log_session_close(event, usage))
    await session.start(
        agent=agent,
        room=ctx.room,
        room_options=room_io.RoomOptions(
            text_input=room_io.TextInputOptions(text_input_cb=make_text_input_handler(bridge)),
            close_on_disconnect=True,
        ),
    )


def create_server(settings: Settings | None = None) -> AgentServer:
    settings = settings or Settings.from_env()
    server = AgentServer(
        ws_url=settings.livekit_url or None,
        api_key=settings.livekit_api_key or None,
        api_secret=settings.livekit_api_secret or None,
        setup_fnc=prewarm,
        log_level=settings.log_level,
    )
    server.rtc_session(sifra_session, agent_name=settings.livekit_agent_name)
    return server


server = create_server()


if __name__ == "__main__":
    cli.run_app(server)
