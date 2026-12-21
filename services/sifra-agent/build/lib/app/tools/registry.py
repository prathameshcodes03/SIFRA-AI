"""Tool registry with validation and error boundaries (no backend calls in Stage 1)."""
from __future__ import annotations

from pydantic import ValidationError

from app.tools.schemas import ToolResult, ToolSpec
from app.utils.logging import get_logger, log_event

logger = get_logger(__name__)


class ToolUnknown(KeyError):
    pass


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, tuple[ToolSpec, object]] = {}

    def register(self, spec: ToolSpec, handler) -> None:
        if spec.name in self._tools:
            raise ValueError(f"tool already registered: {spec.name}")
        self._tools[spec.name] = (spec, handler)

    def spec(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise ToolUnknown(name)
        return self._tools[name][0]

    def names(self) -> list[str]:
        return sorted(self._tools)

    def execute(self, name: str, payload: dict, context: dict | None = None) -> ToolResult:
        try:
            spec, handler = self._tools[name]
        except KeyError:
            return ToolResult(ok=False, error=f"unknown tool: {name}")
        try:
            args = spec.input_model.model_validate(payload)
        except ValidationError as exc:
            return ToolResult(ok=False, error=f"invalid input: {exc.errors()[0]['msg']}")
        try:
            result = handler(args, context or {})
            return result if isinstance(result, ToolResult) else ToolResult(ok=True, data=dict(result))
        except Exception as exc:  # noqa: BLE001 - boundary: never leak internals
            log_event(logger, "tool_failed", tool=name, error_type=type(exc).__name__)
            return ToolResult(ok=False, error="tool execution failed")
