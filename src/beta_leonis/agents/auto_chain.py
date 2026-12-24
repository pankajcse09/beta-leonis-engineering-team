"""Automatic chain for gated plans (Architect → Developer → Reviewer → QA).

The runner polls the task queue. For each approved ``gated_auto`` plan
whose requirements are approved and whose chain is not paused, it:

* dispatches the next eligible automatic task when no Claude Code task
  session is active (the global execution limit still applies), and
* finishes the running automatic session once RESULT.md ends with
  ``BETA-LEONIS-STATUS: COMPLETE`` and the terminal has been quiet for
  ``idle_seconds`` (Claude Code waits at its prompt after finishing).

The session exit is then resolved by ``InteractiveExecutionService``:
COMPLETE → task completed and dependants unlocked; anything else →
chain paused for the human. Claude Code permission prompts are never
answered by Beta Leonis; a session waiting on a prompt keeps producing no
RESULT.md status line, so it is never ended early by the runner.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from beta_leonis.agents.interactive_execution import (
    ExecutionError,
    InteractiveExecutionService,
)
from beta_leonis.integrations.claude_cli import TerminalSessionManager
from beta_leonis.memory.task_queue import TaskQueueStore
from beta_leonis.orchestration import workflow_policy as wf
from beta_leonis.orchestration.models import TaskStatus


logger = logging.getLogger("beta_leonis.execution.auto_chain")


class AutoChainRunner:
    def __init__(
        self,
        task_queue: TaskQueueStore,
        execution: InteractiveExecutionService,
        terminals: TerminalSessionManager,
        idle_seconds: float = 20.0,
        poll_seconds: float = 3.0,
    ):
        self.task_queue = task_queue
        self.execution = execution
        self.terminals = terminals
        self.idle_seconds = idle_seconds
        self.poll_seconds = poll_seconds
        self._task: asyncio.Task | None = None
        self._tick_lock = asyncio.Lock()
        self._finishing: set[str] = set()

    # ---------------------------------------------------------
    # Lifecycle
    # ---------------------------------------------------------

    def start(self):
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="beta-leonis-auto-chain")

    async def stop(self):
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None

    async def _loop(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Automatic chain tick failed")
            await asyncio.sleep(self.poll_seconds)

    # ---------------------------------------------------------
    # One iteration
    # ---------------------------------------------------------

    async def tick(self):
        async with self._tick_lock:
            await self._finish_completed_sessions()
            await self._dispatch_next()

    async def _finish_completed_sessions(self):
        for public in self.terminals.list():
            if public["kind"] != "execution" or not public["active"]:
                continue

            session_id = public["session_id"]
            if session_id in self._finishing:
                continue

            executions = await self.task_queue.get_executions(task_id=public["ref_id"], limit=1)
            if not executions:
                continue

            execution = executions[0]
            if (execution.get("mode") or "manual") != "auto" or execution["terminal_session_id"] != session_id:
                continue

            session = self.terminals.get(session_id)
            if time.monotonic() - session.last_output_monotonic < self.idle_seconds:
                continue

            result = Path(execution["result_file"])
            try:
                if time.time() - result.stat().st_mtime < self.idle_seconds:
                    continue
            except OSError:
                continue

            status, _note = wf.parse_result_status(self.execution._read_result(execution))
            if status is None:
                continue

            # COMPLETE finishes the task; BLOCKED/FAILED ends the session so
            # the chain pauses with the agent's reason.
            self._finishing.add(session_id)
            try:
                logger.info("Ending finished automatic session %s (%s)", session_id, status)
                await self.terminals.stop(session_id, auto_finish=True)
            finally:
                self._finishing.discard(session_id)

    async def _dispatch_next(self):
        if self.terminals.active_count("execution") >= self.terminals.limits.get("execution", 1):
            return

        plans = await self.task_queue.list_plans(limit=500)
        candidates = sorted(
            (
                plan for plan in plans
                if wf.is_gated(plan)
                and plan["status"] == TaskStatus.APPROVED.value
                and not plan.get("auto_paused_reason")
                and plan.get("requirements_state") in {wf.REQ_APPROVED, wf.REQ_NOT_REQUIRED}
            ),
            key=lambda plan: plan["created_at"],
        )

        for plan in candidates:
            tasks = await self.task_queue.get_tasks(plan_id=plan["plan_id"], limit=500)

            # A task left running (awaiting human review) holds the chain.
            if any(task["status"] == TaskStatus.RUNNING.value for task in tasks):
                continue

            tasks_by_id = {task["task_id"]: task for task in tasks}
            # When several tasks are ready, follow the agent order
            # Architect → Developer → Code Reviewer → QA.
            order = {agent: index for index, agent in enumerate(wf.AUTO_AGENTS)}
            for task in sorted(
                tasks,
                key=lambda item: (order.get(item["assigned_agent_id"], 99), item["created_at"]),
            ):
                if not wf.is_auto_task(plan, task) or task["status"] != TaskStatus.QUEUED.value:
                    continue

                evaluation = self.execution._evaluate(
                    task, plan, tasks_by_id, plan.get("requirements_state")
                )
                if not evaluation["eligible"]:
                    continue

                await self._launch(plan, task, evaluation)
                return

    async def _launch(self, plan: dict, task: dict, evaluation: dict):
        task_id = task["task_id"]

        try:
            await self.task_queue.add_event(
                plan["plan_id"],
                "auto_task_dispatched",
                task_id=task_id,
                actor="beta-leonis-auto",
                details={
                    "agent": task["assigned_agent_id"],
                    "risk_level": task["risk_level"],
                    "acknowledged_by": (
                        "requirements approval" if evaluation["requires_acknowledgement"] else None
                    ),
                },
            )
            await self.execution.prepare(task_id, acknowledge_sensitive=True, mode="auto")
            await self.execution.start(task_id, actor="beta-leonis-auto")
        except ExecutionError as exc:
            logger.warning("Automatic dispatch of %s failed: %s", task_id, exc.detail)
            await self.task_queue.set_auto_pause(
                plan["plan_id"],
                f"Could not start {task_id} automatically: {exc.detail}",
                actor="beta-leonis-auto",
            )
