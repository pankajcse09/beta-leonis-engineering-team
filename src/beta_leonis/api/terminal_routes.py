"""Claude Code status, terminal sessions and the terminal WebSocket.

There is deliberately no endpoint that starts an arbitrary command:
sessions are only created by the planning and execution services,
always running the configured Claude Code executable in a validated
Beta Leonis workspace.
"""

import asyncio
import ipaddress
import json
import logging
import os

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect

from beta_leonis.config.settings import get_settings


logger = logging.getLogger("beta_leonis.terminal")

router = APIRouter(tags=["Beta Leonis Claude Code Terminal"])

API_KEY_VARIABLES = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
)


def _manager(request_or_ws):
    return request_or_ws.app.state.terminal_manager


def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host in {"localhost", "testclient"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@router.get("/api/v1/claude/status")
async def claude_status(request: Request):
    """Claude Code CLI availability and redacted authentication status."""

    cli = request.app.state.claude_cli
    auth = await cli.auth_status()

    return {
        "available": cli.available,
        "executable": str(cli.executable) if cli.executable else None,
        "version": await cli.version() if cli.available else None,
        "auth": auth,
        "billing": (
            "Claude subscription via Claude Code"
            if auth.get("first_party_account")
            else "unverified"
        ),
        "child_environment": {
            "allowlisted": True,
            "api_key_variables_removed": True,
            # Booleans only: whether the Beta Leonis server process itself has
            # these variables. They are never passed to Claude Code.
            "server_has_api_key_variables": any(
                os.environ.get(name) for name in API_KEY_VARIABLES
            ),
        },
        "isolation_notice": (
            "Claude Code runs as your macOS user with your permissions. "
            "It is not a sandbox; answer its permission prompts carefully."
        ),
        "limits": request.app.state.terminal_manager.limits,
    }


@router.get("/api/v1/terminal/sessions")
async def list_sessions(request: Request):
    sessions = _manager(request).list()
    return {"count": len(sessions), "items": sessions}


@router.get("/api/v1/terminal/sessions/{session_id}")
async def get_session(request: Request, session_id: str):
    try:
        return _manager(request).get(session_id).public()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/v1/terminal/sessions/{session_id}/stop")
async def stop_session(request: Request, session_id: str):
    try:
        session = await _manager(request).stop(session_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return session.public()


@router.websocket("/api/v1/terminal/sessions/{session_id}/stream")
async def terminal_stream(websocket: WebSocket, session_id: str):
    settings = get_settings()
    origin = websocket.headers.get("origin")
    client_host = websocket.client.host if websocket.client else None

    if origin not in settings.dashboard_origins or not is_loopback(client_host):
        logger.warning("Rejected terminal WebSocket (origin=%r, host=%r)", origin, client_host)
        await websocket.close(code=1008)
        return

    manager = _manager(websocket)

    try:
        queue, snapshot, session = manager.subscribe(session_id)
    except LookupError:
        await websocket.close(code=1008)
        return

    await websocket.accept()

    async def send_status():
        await websocket.send_text(json.dumps({"type": "status", "session": session.public()}))

    try:
        await send_status()

        if snapshot:
            await websocket.send_bytes(snapshot)

        if not session.active:
            await websocket.close(code=1000)
            return

        async def outbound():
            while True:
                kind, payload = await queue.get()

                if kind == "data":
                    await websocket.send_bytes(payload)
                elif kind == "status":
                    await websocket.send_text(json.dumps({"type": "status", "session": payload}))
                elif kind == "closed":
                    return

        async def inbound():
            while True:
                raw = await websocket.receive_text()

                if len(raw) > 70_000:
                    continue

                try:
                    message = json.loads(raw)
                except ValueError:
                    continue

                kind = message.get("type") if isinstance(message, dict) else None

                try:
                    if kind == "input" and isinstance(message.get("data"), str):
                        manager.write(session_id, message["data"].encode("utf-8"))
                    elif kind == "resize":
                        manager.resize(session_id, int(message.get("cols", 120)), int(message.get("rows", 32)))
                except (ValueError, TypeError, LookupError):
                    # Session ended or invalid frame; outbound will close.
                    pass

        tasks = [asyncio.create_task(outbound()), asyncio.create_task(inbound())]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

        for task in pending:
            task.cancel()

        for task in done:
            exc = task.exception()
            if exc and not isinstance(exc, WebSocketDisconnect):
                logger.debug("Terminal stream ended: %r", exc)

        try:
            await websocket.close(code=1000)
        except RuntimeError:
            pass

    except WebSocketDisconnect:
        pass

    finally:
        manager.unsubscribe(session_id, queue)
