"""Stage 1 entry point: configuration + provider health, no fake voice."""
from __future__ import annotations

import json

from app.agent.coach import CoachSession
from app.agent.session_context import SessionContext
from app.config.settings import Settings
from app.utils.logging import configure_logging, log_event, get_logger


def health_report(settings: Settings | None = None) -> dict:
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)
    coach = CoachSession(SessionContext(session_id="health-check"), settings)
    report = coach.health()
    log_event(get_logger("app.main"), "startup", **report["settings"])
    return report


def main() -> None:
    print(json.dumps(health_report(), indent=2))


if __name__ == "__main__":
    main()
