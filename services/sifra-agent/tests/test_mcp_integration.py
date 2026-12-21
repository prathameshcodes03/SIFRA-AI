"""Real MCP stdio integration: agent client -> MCP server -> HTTP backend.

Uses a local aiohttp fake of the Express API, so no database or external
service is involved. Proves tool discovery, Bearer auth forwarding and typed
tool execution across the process boundary.
"""
import asyncio
import os
import sys

from aiohttp import web
from livekit.agents.llm.mcp import MCPServerStdio

WORKOUTS = {
    "workouts": [
        {"id": "w-1", "exercise": "squat", "sets": 3, "reps": 10, "completed": False},
    ]
}


async def _scenario(status=200):
    seen = {}

    async def workouts(request):
        seen["authorization"] = request.headers.get("Authorization")
        if status != 200:
            return web.json_response({"success": False, "message": "nope"}, status=status)
        return web.json_response(WORKOUTS)

    app = web.Application()
    app.router.add_get("/api/workouts", workouts)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    server = MCPServerStdio(
        command=sys.executable,
        args=["-m", "app.mcp.server"],
        env={
            **os.environ,
            "SIFRA_BACKEND_URL": f"http://127.0.0.1:{port}",
            "SIFRA_AGENT_TOKEN": "test-agent-token",
        },
        cwd=os.getcwd(),
        client_session_timeout_seconds=10,
    )
    try:
        await server.initialize()
        tools = {tool.info.name: tool for tool in await server.list_tools()}
        result = await tools["get_workout_plan"]({})
        return seen, result
    finally:
        await server.aclose()
        await runner.cleanup()


def test_mcp_server_executes_backend_tool_with_bearer_auth():
    seen, result = asyncio.run(_scenario())
    assert seen["authorization"] == "Bearer test-agent-token"
    text = str(result)
    assert "w-1" in text
    assert "reps_target" in text


def test_mcp_server_sanitizes_backend_auth_failure():
    seen, result = asyncio.run(_scenario(status=401))
    assert seen["authorization"] == "Bearer test-agent-token"
    text = str(result)
    assert "unauthenticated" in text
    assert "test-agent-token" not in text
