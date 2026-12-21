"""MCP stdio server exposing the SIFRA Express backend as controlled tools.

Every tool is read-only, validates its arguments and calls a fixed backend
path through :class:`BackendClient`. The server never touches the database,
never accepts a URL from the model, and never returns secrets.
"""
from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer

from app.mcp.backend_client import BackendClient, BackendToolError, validate_workout_id

INSTRUCTIONS = (
    "These tools read the signed-in user's real SIFRA workout records from the "
    "Express backend. Use them whenever the user asks about their workout, plan, "
    "history, repetitions or form. Never invent numbers. The `reps` field of a "
    "planned workout is the TARGET, not a live completed count. Form accuracy is "
    "derived from persisted prediction counters and is not calibrated; the models "
    "classify correct vs incorrect form only, they do not diagnose biomechanics."
)

MAX_LIST_ITEMS = 20


def _compact_workout(workout: dict) -> dict:
    return {
        "id": workout.get("id"),
        "exercise": workout.get("exercise"),
        "sets": workout.get("sets"),
        "reps_target": workout.get("reps"),
        "completed": bool(workout.get("completed")),
        "accuracy_percent": workout.get("accuracy"),
        "total_predictions": workout.get("totalPredictions"),
        "correct_predictions": workout.get("correctPredictions"),
        "completed_at": workout.get("completedAt"),
        "created_at": workout.get("createdAt"),
    }


def _tool_error(exc: BackendToolError) -> dict:
    return {"ok": False, "code": exc.code, "error": exc.message}


async def fetch_workout_plan(client: BackendClient) -> dict:
    data = await client.get_json("/api/workouts")
    workouts = data.get("workouts") or []
    active = [_compact_workout(w) for w in workouts if not w.get("completed")][:MAX_LIST_ITEMS]
    completed = [_compact_workout(w) for w in workouts if w.get("completed")][:5]
    return {
        "ok": True,
        "active_count": len(active),
        "active": active,
        "recent_completed": completed,
        "note": "reps_target is the planned target; the backend does not store live completed reps.",
    }


async def fetch_workout_status(client: BackendClient, workout_id: str) -> dict:
    workout_id = validate_workout_id(workout_id)
    data = await client.get_json(f"/api/workouts/{workout_id}")
    return {"ok": True, "workout": _compact_workout(data.get("workout") or {})}


async def fetch_workout_stats(client: BackendClient) -> dict:
    data = await client.get_json("/api/workouts/stats")
    return {"ok": True, "stats": data.get("stats") or {}}


async def fetch_workout_history(client: BackendClient, limit: int = 5) -> dict:
    try:
        limit = max(1, min(int(limit), MAX_LIST_ITEMS))
    except (TypeError, ValueError):
        limit = 5
    data = await client.get_json("/api/workouts")
    completed = [
        _compact_workout(w) for w in (data.get("workouts") or []) if w.get("completed")
    ][:limit]
    return {"ok": True, "count": len(completed), "workouts": completed}


async def fetch_current_exercise(client: BackendClient, workout_id: str | None) -> dict:
    if not workout_id:
        return {
            "ok": True,
            "available": False,
            "reason": "No workout is linked to this voice session.",
        }
    result = await fetch_workout_status(client, workout_id)
    return {"ok": True, "available": True, "workout": result["workout"]}


async def fetch_latest_form_assessment(
    client: BackendClient, workout_id: str | None
) -> dict:
    if not workout_id:
        return {
            "ok": True,
            "available": False,
            "reason": "No workout is linked to this voice session.",
        }
    result = await fetch_workout_status(client, workout_id)
    workout = result["workout"]
    total = workout.get("total_predictions") or 0
    accuracy = workout.get("accuracy_percent")

    if not workout.get("completed"):
        return {
            "ok": True,
            "available": False,
            "reason": "The workout is not completed yet, so no assessment has been stored.",
            "exercise": workout.get("exercise"),
        }
    if accuracy is None and total == 0:
        return {
            "ok": True,
            "available": False,
            "reason": "No scored form samples were stored for this workout.",
            "exercise": workout.get("exercise"),
        }

    return {
        "ok": True,
        "available": True,
        "exercise": workout.get("exercise"),
        "accuracy_percent": accuracy,
        "total_predictions": total,
        "correct_predictions": workout.get("correct_predictions"),
        "calibrated": False,
        "interpretation": (
            "Derived from persisted correct/incorrect form classifications. "
            "The models do not identify specific biomechanical faults."
        ),
        "completed_at": workout.get("completed_at"),
    }


def create_server(client: BackendClient, current_workout_id: str | None = None) -> MCPServer:
    server = MCPServer("sifra-workout", instructions=INSTRUCTIONS)

    @server.tool()
    async def get_workout_plan() -> dict:
        """Get the user's current workout plan and recently completed workouts."""
        try:
            return await fetch_workout_plan(client)
        except BackendToolError as exc:
            return _tool_error(exc)

    @server.tool()
    async def get_workout_status(workout_id: str) -> dict:
        """Get one workout by id: exercise, target sets/reps, completion and accuracy."""
        try:
            return await fetch_workout_status(client, workout_id)
        except BackendToolError as exc:
            return _tool_error(exc)

    @server.tool()
    async def get_current_exercise() -> dict:
        """Get the workout linked to this voice session, if any."""
        try:
            return await fetch_current_exercise(client, current_workout_id)
        except BackendToolError as exc:
            return _tool_error(exc)

    @server.tool()
    async def get_workout_stats() -> dict:
        """Get the user's aggregate workout statistics, streak and accuracy."""
        try:
            return await fetch_workout_stats(client)
        except BackendToolError as exc:
            return _tool_error(exc)

    @server.tool()
    async def get_workout_history(limit: int = 5) -> dict:
        """Get the most recent completed workouts (1-20 items)."""
        try:
            return await fetch_workout_history(client, limit)
        except BackendToolError as exc:
            return _tool_error(exc)

    @server.tool()
    async def get_latest_form_assessment(workout_id: str = "") -> dict:
        """Get the persisted form assessment for a workout (defaults to this session's workout)."""
        try:
            return await fetch_latest_form_assessment(
                client, workout_id.strip() or current_workout_id
            )
        except BackendToolError as exc:
            return _tool_error(exc)

    return server


def backend_url_from_env() -> str:
    return (os.environ.get("SIFRA_BACKEND_URL") or "http://127.0.0.1:3000").strip()


def main() -> None:
    client = BackendClient(
        base_url=backend_url_from_env(),
        token=(os.environ.get("SIFRA_AGENT_TOKEN") or "").strip(),
    )
    create_server(client, os.environ.get("SIFRA_WORKOUT_ID") or None).run("stdio")


if __name__ == "__main__":
    main()
