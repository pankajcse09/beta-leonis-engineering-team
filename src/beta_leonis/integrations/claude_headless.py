"""Headless (print-mode) Claude Code calls for document generation.

Used by the business-first workflow for the planning conversation and
for the Product Manager's requirements specification. Each call runs the
configured Claude Code executable once:

    claude -p --output-format json --tools "" ...

* Authentication: the user's own Claude Code login (Claude subscription).
  The child environment is the same allowlist used for interactive
  sessions, so ``ANTHROPIC_API_KEY`` and custom endpoints are never
  inherited. Beta Leonis never reads or forwards credentials.
* No tools: ``--tools ""`` disables every built-in tool and
  ``--strict-mcp-config`` loads no MCP servers. Claude can only return
  text, so these calls cannot read files, run commands or change
  anything; there is nothing for a human to authorize. Beta Leonis validates
  the returned JSON and writes any files itself.
* Explicit argument list, no shell; prompt passed on stdin.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from pathlib import Path

from pydantic import BaseModel, ValidationError

from beta_leonis.integrations.claude_cli import build_child_env


logger = logging.getLogger("beta_leonis.claude_headless")

MAX_OUTPUT_BYTES = 4 * 1024 * 1024

NO_TOOLS_SETTINGS = json.dumps(
    {"permissions": {"deny": ["Bash", "Edit", "Write", "Read", "WebFetch", "WebSearch", "NotebookEdit"],
                     "disableBypassPermissionsMode": "disable"}},
    separators=(",", ":"),
)


class HeadlessError(RuntimeError):
    """A headless call failed; the message is safe to show the user."""


def extract_json_object(text: str) -> dict:
    """Return the JSON object in Claude's reply (tolerates code fences)."""

    if not text or not text.strip():
        raise HeadlessError("Claude Code returned an empty response.")

    candidate = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", candidate, re.DOTALL)
    if fenced:
        candidate = fenced.group(1)
    else:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start == -1 or end <= start:
            raise HeadlessError("Claude Code did not return a JSON object.")
        candidate = candidate[start : end + 1]

    try:
        value = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise HeadlessError(f"Claude Code returned invalid JSON ({exc.msg} at position {exc.pos}).") from exc

    if not isinstance(value, dict):
        raise HeadlessError("Claude Code did not return a JSON object.")
    return value


def _summarize_validation(exc: ValidationError, limit: int = 8) -> str:
    parts = []
    for error in exc.errors()[:limit]:
        location = ".".join(str(item) for item in error.get("loc", ()))
        parts.append(f"{location}: {error.get('msg')}")
    return "; ".join(parts)


class HeadlessClaudeRunner:
    def __init__(self, executable: Path | None, max_concurrency: int = 2):
        self.executable = executable
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))

    @property
    def available(self) -> bool:
        return self.executable is not None

    def build_args(self, system_prompt: str) -> list[str]:
        return [
            "-p",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--setting-sources",
            "project,local",
            "--strict-mcp-config",
            "--tools",
            "",
            "--settings",
            NO_TOOLS_SETTINGS,
            "--append-system-prompt",
            system_prompt,
        ]

    async def run_text(self, prompt: str, *, system_prompt: str, cwd: Path, timeout: float) -> str:
        if self.executable is None:
            raise HeadlessError("Claude Code CLI was not found. Install it or set CLAUDE_EXECUTABLE.")

        async with self._semaphore:
            process = await asyncio.create_subprocess_exec(
                str(self.executable),
                *self.build_args(system_prompt),
                cwd=str(cwd),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=build_child_env(),
                limit=MAX_OUTPUT_BYTES,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(prompt.encode("utf-8")), timeout=timeout
                )
            except asyncio.TimeoutError as exc:
                process.kill()
                await process.wait()
                raise HeadlessError(f"Claude Code did not answer within {int(timeout)} seconds.") from exc
            except asyncio.CancelledError:
                process.kill()
                await process.wait()
                raise

        output = stdout.decode("utf-8", "replace")
        if process.returncode != 0 and not output.strip():
            # stderr can contain account details; log it, show a generic message.
            logger.warning("Claude Code exited with %s: %s", process.returncode, stderr.decode("utf-8", "replace")[-500:])
            raise HeadlessError(f"Claude Code exited with code {process.returncode}. Check that you are logged in (claude auth status).")

        try:
            envelope = json.loads(output)
        except json.JSONDecodeError as exc:
            raise HeadlessError("Claude Code returned output Beta Leonis could not read.") from exc

        if not isinstance(envelope, dict):
            raise HeadlessError("Claude Code returned output Beta Leonis could not read.")
        if envelope.get("is_error"):
            message = str(envelope.get("result") or envelope.get("subtype") or "unknown error")[:300]
            raise HeadlessError(f"Claude Code reported an error: {message}")

        return str(envelope.get("result") or "")

    async def run_model(
        self,
        prompt: str,
        model: type[BaseModel],
        *,
        system_prompt: str,
        cwd: Path,
        timeout: float,
        repair_attempts: int = 1,
    ) -> BaseModel:
        """Run a prompt and validate the reply; one repair round on bad output."""

        current = prompt
        last_error = ""
        for attempt in range(repair_attempts + 1):
            text = await self.run_text(current, system_prompt=system_prompt, cwd=cwd, timeout=timeout)
            try:
                return model.model_validate(extract_json_object(text))
            except HeadlessError as exc:
                last_error = str(exc)
            except ValidationError as exc:
                last_error = "The JSON did not match the required structure: " + _summarize_validation(exc)

            logger.info("Headless reply rejected (attempt %s): %s", attempt + 1, last_error)
            current = (
                prompt
                + "\n\n# CORRECTION REQUIRED\n\nYour previous reply was rejected: "
                + last_error
                + "\nReply again with ONLY the JSON object, exactly in the required structure."
            )

        raise HeadlessError(last_error or "Claude Code did not return a usable reply.")
