"""Structured JSON logging with secret redaction."""
from __future__ import annotations

import json
import logging
import re

SECRET_KEY = re.compile(r"(key|secret|token|password|authorization)", re.I)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {"level": record.levelname, "logger": record.name,
                   "message": record.getMessage()}
        fields = getattr(record, "fields", None)
        if fields:
            payload.update(redact(fields))
        return json.dumps(payload, default=str)


def redact(data: dict) -> dict:
    out = {}
    for k, v in data.items():
        out[k] = "***" if SECRET_KEY.search(str(k)) else v
    return out


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level.upper())


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields) -> None:
    logger.log(level, event, extra={"fields": {"event": event, **fields}})
