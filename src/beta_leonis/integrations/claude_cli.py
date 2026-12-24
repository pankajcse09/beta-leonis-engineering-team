"""Interactive Claude Code CLI integration.

Beta Leonis launches the locally installed, already-authenticated Claude
Code CLI inside a pseudo-terminal (PTY) and relays terminal bytes to
the dashboard over a WebSocket. Authentication remains the
responsibility of Claude Code itself: Beta Leonis never reads, copies or
forwards credentials, and it strips API-key and endpoint variables from
the child environment so the CLI uses the first-party Claude account.

This is NOT a sandbox. Claude Code runs with the user's OS permissions;
its own interactive permission prompts are preserved and must be
answered by the human in the terminal.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import os
import re
import shutil
import signal
import struct
import subprocess
import termios
import time

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable
from uuid import uuid4


logger = logging.getLogger("beta_leonis.claude_cli")


SESSION_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")

# Only these variables are passed to Claude Code. Everything else,
# including ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL,
# CLAUDE_CODE_USE_BEDROCK / VERTEX and any Beta Leonis secrets, is dropped.
SAFE_ENV_KEYS = (
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "PATH",
    "LANG",
    "TMPDIR",
    "TZ",
)

# Fields of `claude auth status --json` that are safe to show.
SAFE_AUTH_FIELDS = {
    "loggedIn": "logged_in",
    "authMethod": "auth_method",
    "apiProvider": "api_provider",
    "subscriptionType": "subscription_type",
}

MAX_SCROLLBACK_BYTES = 512 * 1024
MAX_INPUT_BYTES = 64 * 1024
SUBSCRIBER_QUEUE_SIZE = 2048


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_child_env() -> dict[str, str]:
    """Build a minimal environment for the Claude Code process."""

    env = {
        key: os.environ[key]
        for key in SAFE_ENV_KEYS
        if key in os.environ
    }

    for key, value in os.environ.items():
        if key.startswith("LC_"):
            env[key] = value

    env.setdefault("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"

    return env


def resolve_executable(configured: str | None) -> Path | None:
    """Resolve the configured Claude Code executable, if usable."""

    candidate = configured or shutil.which("claude")

    if not candidate:
        return None

    path = Path(candidate).expanduser()

    if not path.is_absolute():
        return None

    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return None

    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        return None

    # Keep the configured (possibly symlinked) path for launching so
    # that wrapper scripts behave as they do in the user's shell.
    return path


class ClaudeCliUnavailable(RuntimeError):
    pass


class ClaudeCli:
    """Thin, read-only helper around the Claude Code executable."""

    def __init__(self, executable: Path | None):
        self.executable = executable
        self._auth_cache: tuple[float, dict] | None = None

    @property
    def available(self) -> bool:
        return self.executable is not None

    async def _run(self, args: list[str], timeout: float = 20.0):
        if self.executable is None:
            raise ClaudeCliUnavailable("Claude Code CLI was not found.")

        process = await asyncio.create_subprocess_exec(
            str(self.executable),
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=build_child_env(),
        )

        try:
            stdout, _stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            raise

        return process.returncode, stdout.decode("utf-8", "replace")

    async def version(self) -> str | None:
        try:
            code, output = await self._run(["--version"], timeout=15)
        except Exception:
            return None

        return output.strip()[:100] if code == 0 else None

    async def auth_status(self, max_age: float = 60.0) -> dict:
        """Return a redacted summary of Claude Code authentication."""

        if self._auth_cache and time.monotonic() - self._auth_cache[0] < max_age:
            return self._auth_cache[1]

        summary: dict = {
            "checked": False,
            "logged_in": False,
            "auth_method": None,
            "api_provider": None,
            "subscription_type": None,
            "first_party_account": False,
            "error": None,
        }

        try:
            code, output = await self._run(["auth", "status", "--json"])
            data = json.loads(output)

            for source, target in SAFE_AUTH_FIELDS.items():
                value = data.get(source)
                if isinstance(value, (str, bool)) or value is None:
                    summary[target] = value

            summary["checked"] = True
            summary["first_party_account"] = bool(
                summary["logged_in"]
                and summary["auth_method"] == "claude.ai"
                and summary["api_provider"] == "firstParty"
            )

            if code != 0 and not summary["logged_in"]:
                summary["error"] = "Claude Code reports that it is not signed in."

        except ClaudeCliUnavailable as exc:
            summary["error"] = str(exc)
        except asyncio.TimeoutError:
            summary["error"] = "Timed out while checking Claude Code authentication."
        except (ValueError, OSError):
            summary["error"] = "Unable to read Claude Code authentication status."

        self._auth_cache = (time.monotonic(), summary)

        return summary


ExitCallback = Callable[["TerminalSession"], Awaitable[None]]
OutputCallback = Callable[["TerminalSession"], Awaitable[None]]


@dataclass
class TerminalSession:
    session_id: str
    kind: str  # "planning" | "execution"
    ref_id: str  # planning ID or task ID
    plan_id: str
    workspace: str
    argv_display: list[str]
    status: str = "starting"  # starting | running | exited | stopped | failed
    pid: int | None = None
    exit_code: int | None = None
    created_at: str = field(default_factory=utc_now)
    started_at: str | None = None
    ended_at: str | None = None
    stop_requested: bool = False
    # Set when Beta Leonis ends a finished automatic task (not a user stop).
    auto_finish: bool = False
    received_output: bool = False
    # time.monotonic() of the most recent terminal output.
    last_output_monotonic: float = field(default_factory=time.monotonic)
    cols: int = 120
    rows: int = 32

    _process: subprocess.Popen | None = field(default=None, repr=False)
    _master_fd: int | None = field(default=None, repr=False)
    _buffer: bytearray = field(default_factory=bytearray, repr=False)
    _subscribers: set = field(default_factory=set, repr=False)
    _waiter: asyncio.Task | None = field(default=None, repr=False)
    _on_exit: ExitCallback | None = field(default=None, repr=False)
    _on_first_output: OutputCallback | None = field(default=None, repr=False)

    @property
    def active(self) -> bool:
        return self.status in {"starting", "running"}

    def public(self) -> dict:
        return {
            "session_id": self.session_id,
            "kind": self.kind,
            "ref_id": self.ref_id,
            "plan_id": self.plan_id,
            "workspace": self.workspace,
            "command": self.argv_display,
            "status": self.status,
            "active": self.active,
            "pid": self.pid,
            "exit_code": self.exit_code,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "stop_requested": self.stop_requested,
            "auto_finish": self.auto_finish,
            "cols": self.cols,
            "rows": self.rows,
        }


class TerminalSessionManager:
    """Owns interactive Claude Code processes running in PTYs."""

    def __init__(
        self,
        cli: ClaudeCli,
        limits: dict[str, int] | None = None,
        history_size: int = 50,
    ):
        self.cli = cli
        self.limits = limits or {"planning": 1, "execution": 1}
        self.history_size = history_size
        self.sessions: dict[str, TerminalSession] = {}
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------
    # Lookup
    # ---------------------------------------------------------

    def get(self, session_id: str) -> TerminalSession:
        if not isinstance(session_id, str) or not SESSION_ID_PATTERN.fullmatch(session_id):
            raise LookupError("Terminal session not found")

        session = self.sessions.get(session_id)

        if session is None:
            raise LookupError("Terminal session not found")

        return session

    def active_for(self, kind: str, ref_id: str) -> TerminalSession | None:
        for session in self.sessions.values():
            if session.kind == kind and session.ref_id == ref_id and session.active:
                return session
        return None

    def latest_for(self, kind: str, ref_id: str) -> TerminalSession | None:
        matches = [
            session
            for session in self.sessions.values()
            if session.kind == kind and session.ref_id == ref_id
        ]
        return max(matches, key=lambda s: s.created_at) if matches else None

    def list(self) -> list[dict]:
        return [
            session.public()
            for session in sorted(
                self.sessions.values(),
                key=lambda s: s.created_at,
                reverse=True,
            )
        ]

    def active_count(self, kind: str) -> int:
        return sum(
            1 for session in self.sessions.values()
            if session.kind == kind and session.active
        )

    # ---------------------------------------------------------
    # Lifecycle
    # ---------------------------------------------------------

    async def start(
        self,
        kind: str,
        ref_id: str,
        plan_id: str,
        workspace: Path,
        args: list[str],
        on_exit: ExitCallback | None = None,
        on_first_output: OutputCallback | None = None,
    ) -> TerminalSession:
        if kind not in self.limits:
            raise ValueError("Unknown terminal session kind")

        if self.cli.executable is None:
            raise ClaudeCliUnavailable(
                "Claude Code CLI was not found. Install it or set CLAUDE_EXECUTABLE."
            )

        workspace = Path(workspace)

        if not workspace.is_dir():
            raise LookupError("Workspace not found")

        async with self._lock:
            existing = self.active_for(kind, ref_id)

            if existing is not None:
                raise ValueError(
                    "A Claude Code session is already running for this item."
                )

            if self.active_count(kind) >= self.limits[kind]:
                raise ValueError(
                    f"Maximum concurrent {kind} sessions reached "
                    f"({self.limits[kind]}). Stop the active session first."
                )

            argv = [str(self.cli.executable), *args]

            session = TerminalSession(
                session_id=uuid4().hex,
                kind=kind,
                ref_id=ref_id,
                plan_id=plan_id,
                workspace=str(workspace),
                argv_display=_display_argv(argv),
                _on_exit=on_exit,
                _on_first_output=on_first_output,
            )

            master_fd, slave_fd = os.openpty()

            try:
                _set_winsize(master_fd, session.rows, session.cols)

                # Explicit argument list; never a shell.
                process = subprocess.Popen(
                    argv,
                    stdin=slave_fd,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    cwd=str(workspace),
                    env=build_child_env(),
                    start_new_session=True,
                    close_fds=True,
                    shell=False,
                )

            except Exception:
                os.close(master_fd)
                os.close(slave_fd)
                raise

            os.close(slave_fd)
            os.set_blocking(master_fd, False)

            session._process = process
            session._master_fd = master_fd
            session.pid = process.pid
            session.status = "running"
            session.started_at = utc_now()

            loop = asyncio.get_running_loop()
            loop.add_reader(master_fd, self._on_readable, session)

            session._waiter = asyncio.create_task(
                self._wait(session),
                name=f"beta-leonis-claude-{session.session_id}",
            )

            self.sessions[session.session_id] = session
            self._trim_history()

            logger.info(
                "Claude Code %s session %s started (pid %s) for %s",
                kind,
                session.session_id,
                process.pid,
                ref_id,
            )

            return session

    def _trim_history(self):
        finished = sorted(
            (s for s in self.sessions.values() if not s.active),
            key=lambda s: s.created_at,
        )

        while len(finished) > self.history_size:
            oldest = finished.pop(0)
            self.sessions.pop(oldest.session_id, None)

    def _on_readable(self, session: TerminalSession):
        fd = session._master_fd

        if fd is None:
            return

        try:
            data = os.read(fd, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""

        if not data:
            self._detach_reader(session)
            return

        self._publish(session, data)

        if not session.received_output:
            session.received_output = True

            if session._on_first_output is not None:
                asyncio.create_task(_safe_call(session._on_first_output, session))

    def _publish(self, session: TerminalSession, data: bytes):
        session.last_output_monotonic = time.monotonic()
        session._buffer.extend(data)

        overflow = len(session._buffer) - MAX_SCROLLBACK_BYTES
        if overflow > 0:
            del session._buffer[:overflow]

        for queue in list(session._subscribers):
            try:
                queue.put_nowait(("data", data))
            except asyncio.QueueFull:
                # Slow consumer: drop it rather than block the PTY.
                session._subscribers.discard(queue)
                try:
                    queue.put_nowait(("closed", None))
                except asyncio.QueueFull:
                    pass

    def _detach_reader(self, session: TerminalSession):
        fd = session._master_fd

        if fd is None:
            return

        try:
            asyncio.get_running_loop().remove_reader(fd)
        except Exception:
            pass

    async def _wait(self, session: TerminalSession):
        process = session._process
        assert process is not None

        exit_code = await asyncio.to_thread(process.wait)

        # Drain any final output.
        fd = session._master_fd
        if fd is not None:
            self._detach_reader(session)
            while True:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    break
                if not data:
                    break
                self._publish(session, data)

            try:
                os.close(fd)
            except OSError:
                pass

            session._master_fd = None

        session.exit_code = exit_code
        session.ended_at = utc_now()
        session.status = "stopped" if session.stop_requested else "exited"

        for queue in list(session._subscribers):
            try:
                queue.put_nowait(("status", session.public()))
                queue.put_nowait(("closed", None))
            except asyncio.QueueFull:
                pass

        logger.info(
            "Claude Code session %s ended with exit code %s",
            session.session_id,
            exit_code,
        )

        if session._on_exit is not None:
            await _safe_call(session._on_exit, session)

    async def stop(
        self,
        session_id: str,
        grace_seconds: float = 5.0,
        auto_finish: bool = False,
    ) -> TerminalSession:
        session = self.get(session_id)

        if not session.active or session._process is None:
            return session

        session.stop_requested = True
        session.auto_finish = auto_finish
        _signal_group(session._process.pid, signal.SIGTERM)

        try:
            await asyncio.wait_for(asyncio.shield(session._waiter), timeout=grace_seconds)
        except asyncio.TimeoutError:
            _signal_group(session._process.pid, signal.SIGKILL)
            try:
                await asyncio.wait_for(asyncio.shield(session._waiter), timeout=grace_seconds)
            except asyncio.TimeoutError:
                logger.error("Claude Code session %s did not exit", session_id)

        return session

    async def shutdown(self):
        for session in list(self.sessions.values()):
            if session.active:
                try:
                    await self.stop(session.session_id, grace_seconds=3.0)
                except Exception:
                    logger.exception("Unable to stop session %s", session.session_id)

    # ---------------------------------------------------------
    # Terminal I/O
    # ---------------------------------------------------------

    def write(self, session_id: str, data: bytes):
        session = self.get(session_id)

        if not session.active or session._master_fd is None:
            raise ValueError("Terminal session is not running")

        if len(data) > MAX_INPUT_BYTES:
            raise ValueError("Terminal input is too large")

        view = memoryview(data)
        deadline = time.monotonic() + 2.0

        while view:
            try:
                written = os.write(session._master_fd, view)
                view = view[written:]
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise ValueError("Terminal input buffer is full")
                time.sleep(0.01)

    def resize(self, session_id: str, cols: int, rows: int):
        session = self.get(session_id)

        cols = max(20, min(int(cols), 500))
        rows = max(5, min(int(rows), 200))

        session.cols = cols
        session.rows = rows

        if session.active and session._master_fd is not None:
            _set_winsize(session._master_fd, rows, cols)

            if session._process is not None:
                # The child has no controlling terminal, so deliver
                # SIGWINCH to its process group explicitly.
                _signal_group(session._process.pid, signal.SIGWINCH)

    def subscribe(self, session_id: str) -> tuple[asyncio.Queue, bytes, TerminalSession]:
        session = self.get(session_id)
        queue: asyncio.Queue = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)

        if session.active:
            session._subscribers.add(queue)

        return queue, bytes(session._buffer), session

    def unsubscribe(self, session_id: str, queue: asyncio.Queue):
        session = self.sessions.get(session_id)

        if session is not None:
            session._subscribers.discard(queue)


def _display_argv(argv: list[str]) -> list[str]:
    """Shorten long arguments (prompts / settings) for display."""

    display = []
    for arg in argv:
        display.append(arg if len(arg) <= 120 else arg[:117] + "...")
    return display


def _set_winsize(fd: int, rows: int, cols: int):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _signal_group(pid: int, sig: int):
    try:
        os.killpg(os.getpgid(pid), sig)
    except (ProcessLookupError, PermissionError):
        pass


async def _safe_call(callback, session):
    try:
        await callback(session)
    except Exception:
        logger.exception("Terminal session callback failed for %s", session.session_id)
