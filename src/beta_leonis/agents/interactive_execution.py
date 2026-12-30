"""Human-supervised task execution through interactive Claude Code.

Lifecycle of one attempt::

    queued --prepare--> (execution: prepared)
           --start----> task running, Claude Code session in a PTY
           --exit-----> (execution: awaiting_review)  task still running
           --submit---> task completed (explicit human action only)
           --fail-----> task failed (retry allowed within max_attempts)
           --cancel---> task back to queued (attempt counted)

In the manual workflow a Claude Code process exiting never completes a
task by itself. In the gated automatic workflow (see
``beta_leonis.orchestration.workflow_policy``) an *automatic* execution
is completed only when RESULT.md ends with ``BETA-LEONIS-STATUS: COMPLETE`` and
the session finished cleanly; anything else pauses the chain for a human.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import subprocess

from pathlib import Path
from uuid import uuid4

from beta_leonis.agents.cli_policies import (
    build_execution_prompt,
    build_execution_system_append,
    get_agent_policy,
    render_task_instructions,
)
from beta_leonis.agents.registry import AgentRegistry
from beta_leonis.agents.workspace_manager import WorkspaceManager
from beta_leonis.integrations.claude_cli import (
    TerminalSession,
    TerminalSessionManager,
    build_child_env,
)
from beta_leonis.memory.task_queue import TaskQueueStore
from beta_leonis.orchestration.models import TaskStatus
from beta_leonis.orchestration import workflow_policy as wf


APPROVED_DIR = (".beta-leonis", "approved")
APPROVED_FILES = ("BUSINESS_PLAN.md", "SRS.md", "requirements.json", "business_plan.json")


def approved_inputs(workspace: Path) -> list[str]:
    """Approved business plan / requirements artifacts in the workspace."""

    directory = workspace.joinpath(*APPROVED_DIR)
    return [
        "/".join((*APPROVED_DIR, name))
        for name in APPROVED_FILES
        if (directory / name).is_file() and not (directory / name).is_symlink()
    ]


logger = logging.getLogger("beta_leonis.execution.interactive")

TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$")
SENSITIVE_RISKS = {"high", "critical"}
MAX_RESULT_PREVIEW = 64 * 1024


MANAGED_MESSAGE = (
    "Managed by the Requirements Review Center: the Product Manager writes the requirements there, "
    "and approving them completes this task."
)


class ExecutionError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def validate_task_id(task_id: str) -> str:
    if not isinstance(task_id, str) or not TASK_ID_PATTERN.fullmatch(task_id):
        raise ExecutionError(422, "Invalid task ID.")
    return task_id


class InteractiveExecutionService:
    def __init__(
        self,
        task_queue: TaskQueueStore,
        terminals: TerminalSessionManager,
        registry: AgentRegistry | None = None,
        workspace_manager_factory=WorkspaceManager,
    ):
        self.task_queue = task_queue
        self.terminals = terminals
        self.registry = registry or AgentRegistry()
        self.workspace_manager_factory = workspace_manager_factory
        self._lock = asyncio.Lock()

    # ---------------------------------------------------------
    # Eligibility
    # ---------------------------------------------------------

    def _evaluate(
        self,
        task: dict,
        plan: dict | None,
        tasks_by_id: dict,
        req_state: str | None = None,
    ) -> dict:
        reasons: list[str] = []
        blocked_by: list[dict] = []

        if req_state is None:
            req_state = wf.requirements_state(
                plan,
                wf.pm_counts_from_tasks(
                    item for item in tasks_by_id.values() if item["plan_id"] == task["plan_id"]
                ),
            )

        if plan is None or plan["status"] != TaskStatus.APPROVED.value:
            reasons.append(
                f"Plan is not approved (status: {plan['status'] if plan else 'missing'})."
            )

        for dependency_id in task["depends_on"]:
            dependency = tasks_by_id.get(dependency_id)
            status = dependency["status"] if dependency else "missing"

            if status != TaskStatus.COMPLETED.value:
                blocked_by.append(
                    {
                        "task_id": dependency_id,
                        "title": dependency["title"] if dependency else None,
                        "status": status,
                    }
                )

        if task["status"] != TaskStatus.QUEUED.value and not (
            task["status"] == TaskStatus.BLOCKED.value and blocked_by
        ):
            reasons.append(f"Task status is {task['status']}, not queued.")

        if blocked_by:
            reasons.append(
                "Waiting for dependencies: "
                + ", ".join(f"{d['task_id']} ({d['status']})" for d in blocked_by)
            )

        gate = wf.gate_reason(plan, task, req_state)
        if gate and task["status"] in {TaskStatus.QUEUED.value, TaskStatus.BLOCKED.value}:
            reasons.append(gate)

        managed = wf.is_managed_requirements_task(plan, task)
        if managed:
            reasons.append(MANAGED_MESSAGE)

        registered = True
        try:
            self.registry.get_agent(task["assigned_agent_id"])
            policy = get_agent_policy(task["assigned_agent_id"])
        except KeyError:
            registered = False
            policy = None
            reasons.append(f"Agent {task['assigned_agent_id']} is not registered.")

        sensitive = bool(
            task["risk_level"] in SENSITIVE_RISKS
            or (policy is not None and policy.sensitive)
        )

        return {
            "eligible": not reasons,
            "reasons": reasons,
            "blocked_by": blocked_by,
            "agent_registered": registered,
            "requires_acknowledgement": sensitive,
            "permission_mode": policy.permission_mode if policy else None,
            "requirements_gate": gate,
            "automatic": wf.is_auto_task(plan, task),
            "managed_by": "requirements_review" if managed else None,
        }

    async def _load(self, task_id: str):
        task = await self.task_queue.get_task(task_id)

        if task is None:
            raise ExecutionError(404, "Task not found.")

        plan = await self.task_queue.get_plan(task["plan_id"])
        siblings = await self.task_queue.get_tasks(plan_id=task["plan_id"], limit=500)

        return task, plan, {item["task_id"]: item for item in siblings}

    async def _guard_managed(self, task_id: str) -> None:
        task = await self.task_queue.get_task(task_id)
        if task is None:
            return
        plan = await self.task_queue.get_plan(task["plan_id"])
        if wf.is_managed_requirements_task(plan, task):
            raise ExecutionError(409, MANAGED_MESSAGE)

    async def queue(self) -> dict:
        plans = {plan["plan_id"]: plan for plan in await self.task_queue.list_plans(limit=500)}
        tasks = await self.task_queue.get_tasks(limit=500)
        tasks_by_id = {task["task_id"]: task for task in tasks}

        items = []
        for task in tasks:
            plan = plans.get(task["plan_id"])

            if plan is None or plan["status"] != TaskStatus.APPROVED.value:
                continue

            req_state = plan.get("requirements_state")

            executions = await self.task_queue.get_executions(task_id=task["task_id"], limit=1)
            terminal = self.terminals.active_for("execution", task["task_id"])

            items.append(
                {
                    "task": task,
                    "plan": {
                        "plan_id": plan["plan_id"],
                        "project_name": plan.get("project_name"),
                        "objective": plan["objective"],
                        "workflow_mode": plan.get("workflow_mode"),
                    },
                    "eligibility": self._evaluate(task, plan, tasks_by_id, req_state),
                    "latest_execution": executions[0] if executions else None,
                    "terminal": terminal.public() if terminal else None,
                }
            )

        active = [
            session for session in self.terminals.list()
            if session["kind"] == "execution" and session["active"]
        ]

        workflows = []
        for plan in plans.values():
            if not wf.is_gated(plan) or plan["status"] != TaskStatus.APPROVED.value:
                continue
            plan_tasks = [task for task in tasks if task["plan_id"] == plan["plan_id"]]
            workflows.append(
                {
                    "plan_id": plan["plan_id"],
                    "project_name": plan.get("project_name"),
                    "objective": plan["objective"],
                    "requirements_state": plan.get("requirements_state"),
                    "auto_paused_reason": plan.get("auto_paused_reason"),
                    **wf.chain_summary(plan, plan_tasks, plan.get("requirements_state")),
                }
            )

        return {
            "max_concurrency": self.terminals.limits.get("execution", 1),
            "active_sessions": active,
            "count": len(items),
            "items": items,
            "workflows": workflows,
        }

    async def details(self, task_id: str) -> dict:
        validate_task_id(task_id)
        task, plan, tasks_by_id = await self._load(task_id)
        executions = await self.task_queue.get_executions(task_id=task_id, limit=50)
        terminal = self.terminals.latest_for("execution", task_id)

        return {
            "task": task,
            "eligibility": self._evaluate(task, plan, tasks_by_id),
            "executions": executions,
            "terminal": terminal.public() if terminal else None,
            "result_preview": self._result_preview(executions[0]) if executions else None,
        }

    def _result_preview(self, execution: dict) -> dict:
        path = Path(execution["result_file"])

        try:
            manager = self.workspace_manager_factory()
            checked = manager.safe_file(path.parent, path.name)
        except (ValueError, PermissionError, OSError):
            return {"exists": False, "content": None, "truncated": False}

        if not checked.is_file():
            return {"exists": False, "content": None, "truncated": False}

        data = checked.read_bytes()[: MAX_RESULT_PREVIEW + 1]

        return {
            "exists": True,
            "content": data[:MAX_RESULT_PREVIEW].decode("utf-8", "replace"),
            "truncated": len(data) > MAX_RESULT_PREVIEW,
        }

    # ---------------------------------------------------------
    # Prepare
    # ---------------------------------------------------------

    def _project_workspace(self, plan_id: str) -> Path:
        manager = self.workspace_manager_factory()
        workspace = manager.create(f"project-{plan_id}")

        if not (workspace / ".git").exists() and shutil.which("git"):
            # A local repository keeps agent Git commands inside the
            # project workspace (never the Beta Leonis repository). Nothing
            # is pushed anywhere.
            try:
                subprocess.run(
                    ["git", "init", "--quiet"],
                    cwd=str(workspace),
                    env=build_child_env(),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=15,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                logger.warning("git init failed for workspace %s", workspace)

        return workspace

    async def prepare(
        self,
        task_id: str,
        acknowledge_sensitive: bool,
        mode: str = "manual",
    ) -> dict:
        validate_task_id(task_id)

        async with self._lock:
            task, plan, tasks_by_id = await self._load(task_id)
            evaluation = self._evaluate(task, plan, tasks_by_id)

            if not evaluation["eligible"]:
                raise ExecutionError(409, " ".join(evaluation["reasons"]))

            if evaluation["requires_acknowledgement"] and not acknowledge_sensitive:
                raise ExecutionError(
                    428,
                    "This task is sensitive (high/critical risk or DevOps). "
                    "Explicit human acknowledgement is required before execution.",
                )

            latest = await self.task_queue.get_executions(task_id=task_id, limit=1)

            if latest and latest[0]["status"] == "prepared":
                if (latest[0].get("mode") or "manual") != mode:
                    return await self.task_queue.update_execution(latest[0]["execution_id"], mode=mode)
                return latest[0]

            policy = get_agent_policy(task["assigned_agent_id"])
            manager = self.workspace_manager_factory()

            try:
                workspace = self._project_workspace(task["plan_id"])
                task_dir = manager.subdirectory(workspace, ".beta-leonis", "tasks", task_id)
            except (ValueError, PermissionError, RuntimeError) as exc:
                raise ExecutionError(403, f"Workspace validation failed: {exc}") from exc

            attempt = task["attempt_count"] + 1
            instruction_file = manager.safe_file(task_dir, "TASK.md")
            result_file = manager.safe_file(task_dir, "RESULT.md")

            # Preserve an earlier attempt's result instead of overwriting it.
            if result_file.is_file():
                result_file.rename(task_dir / f"RESULT-attempt-{task['attempt_count']}-{uuid4().hex[:6]}.md")

            relative = f".beta-leonis/tasks/{task_id}"
            dependencies = [tasks_by_id[dep] for dep in task["depends_on"] if dep in tasks_by_id]

            instruction_file.write_text(
                render_task_instructions(
                    policy=policy,
                    task=task,
                    plan=plan,
                    dependencies=dependencies,
                    task_dir_relative=relative,
                    attempt=attempt,
                    review_feedback=(
                        plan.get("requirements_comment")
                        if task["assigned_agent_id"] == wf.REQUIREMENTS_AGENT
                        and plan.get("requirements_status") == "changes_requested"
                        else None
                    ),
                    approved_inputs=approved_inputs(workspace),
                ),
                encoding="utf-8",
            )

            return await self.task_queue.create_execution(
                execution_id=uuid4().hex,
                task_id=task_id,
                plan_id=task["plan_id"],
                agent_id=task["assigned_agent_id"],
                attempt=attempt,
                workspace=str(workspace),
                instruction_file=str(instruction_file),
                result_file=str(result_file),
                mode=mode,
            )

    # ---------------------------------------------------------
    # Start / resume
    # ---------------------------------------------------------

    async def start(self, task_id: str, actor: str = "owner") -> dict:
        validate_task_id(task_id)
        await self._guard_managed(task_id)

        async with self._lock:
            task, plan, tasks_by_id = await self._load(task_id)
            latest = await self.task_queue.get_executions(task_id=task_id, limit=1)

            if not latest:
                raise ExecutionError(409, "Prepare the execution before starting Claude Code.")

            execution = latest[0]
            policy = get_agent_policy(task["assigned_agent_id"])
            relative = f".beta-leonis/tasks/{task_id}"
            workspace = Path(execution["workspace"])

            manager = self.workspace_manager_factory()
            try:
                workspace = manager.resolve_existing(workspace.name)
            except (LookupError, ValueError, PermissionError) as exc:
                raise ExecutionError(403, "Execution workspace failed validation.") from exc

            resume = False

            if execution["status"] == "prepared":
                evaluation = self._evaluate(task, plan, tasks_by_id)
                if not evaluation["eligible"]:
                    raise ExecutionError(409, " ".join(evaluation["reasons"]))

                if self.terminals.active_count("execution") >= self.terminals.limits["execution"]:
                    raise ExecutionError(
                        409,
                        "Maximum execution concurrency reached. Stop the active session first.",
                    )

                try:
                    await self.task_queue.claim_task(task_id, task["assigned_agent_id"])
                except (ValueError, PermissionError) as exc:
                    raise ExecutionError(409, str(exc)) from exc

            elif execution["status"] in {"awaiting_review", "running"} and task["status"] == TaskStatus.RUNNING.value:
                resume = True
            else:
                raise ExecutionError(
                    409,
                    f"Execution cannot be started from status {execution['status']}.",
                )

            prompt = build_execution_prompt(relative, policy)
            args = policy.build_args(prompt, build_execution_system_append(policy))

            if resume:
                prompt = (
                    f"Continue the Beta Leonis task described in {relative}/TASK.md. "
                    f"Update {relative}/RESULT.md as your last action, ending with "
                    "'BETA-LEONIS-STATUS: COMPLETE' (or 'BETA-LEONIS-STATUS: BLOCKED: <reason>'), then stop."
                    + (
                        " Keep the 'BETA-LEONIS-RISK:' line directly above it up to date."
                        if policy.key in wf.RISK_AGENTS
                        else ""
                    )
                )
                args = ["--continue", *policy.build_args(prompt, build_execution_system_append(policy))]

            try:
                terminal = await self.terminals.start(
                    kind="execution",
                    ref_id=task_id,
                    plan_id=task["plan_id"],
                    workspace=workspace,
                    args=args,
                    on_exit=self._on_exit,
                    on_first_output=self._on_first_output,
                )
            except Exception as exc:
                if not resume:
                    await self.task_queue.cancel_running_task(
                        task_id,
                        reason=f"Claude Code failed to start: {type(exc).__name__}",
                        actor="beta-leonis",
                    )
                    await self.task_queue.update_execution(
                        execution["execution_id"],
                        status="failed",
                        error=f"Claude Code failed to start: {exc}"[:1000],
                    )
                status = 409 if isinstance(exc, ValueError) else 503
                raise ExecutionError(status, f"Unable to start Claude Code: {exc}") from exc

            from beta_leonis.integrations.claude_cli import utc_now

            await self.task_queue.update_execution(
                execution["execution_id"],
                status="running",
                terminal_session_id=terminal.session_id,
                started_at=execution["started_at"] or utc_now(),
                finished_at=None,
                exit_code=None,
            )

            await self.task_queue.add_event(
                task["plan_id"],
                "task_execution_resumed" if resume else "task_execution_started",
                task_id=task_id,
                actor=actor,
                details={
                    "execution_id": execution["execution_id"],
                    "terminal_session_id": terminal.session_id,
                    "agent": task["assigned_agent_id"],
                    "permission_mode": policy.permission_mode,
                    "mode": execution.get("mode") or "manual",
                },
            )

            return terminal.public()

    async def _on_first_output(self, terminal: TerminalSession):
        await self.task_queue.add_event(
            terminal.plan_id,
            "claude_connected",
            task_id=terminal.ref_id,
            details={
                "terminal_session_id": terminal.session_id,
                "session_kind": "execution",
            },
        )

    async def _on_exit(self, terminal: TerminalSession):
        from beta_leonis.integrations.claude_cli import utc_now

        executions = await self.task_queue.get_executions(task_id=terminal.ref_id, limit=5)
        execution = next(
            (item for item in executions if item["terminal_session_id"] == terminal.session_id),
            None,
        )

        if execution is None:
            return

        task = await self.task_queue.get_task(terminal.ref_id)
        result_exists = Path(execution["result_file"]).is_file()

        if execution["status"] == "running" and task and task["status"] == TaskStatus.RUNNING.value:
            await self.task_queue.update_execution(
                execution["execution_id"],
                status="awaiting_review",
                exit_code=terminal.exit_code,
                finished_at=utc_now(),
            )

        automatic = (execution.get("mode") or "manual") == "auto"

        await self.task_queue.add_event(
            terminal.plan_id,
            "claude_task_session_ended",
            task_id=terminal.ref_id,
            details={
                "execution_id": execution["execution_id"],
                "exit_code": terminal.exit_code,
                "stopped_by_user": terminal.stop_requested and not terminal.auto_finish,
                "finished_by_beta_leonis": terminal.auto_finish,
                "result_file_present": result_exists,
                "note": (
                    "Automatic task: Beta Leonis checks RESULT.md for BETA-LEONIS-STATUS: COMPLETE."
                    if automatic
                    else "Awaiting human review; the task is not completed automatically."
                ),
            },
        )

        if automatic and task and task["status"] == TaskStatus.RUNNING.value:
            await self._resolve_automatic(terminal, execution, task)

    def _read_result(self, execution: dict) -> str | None:
        preview = self._result_preview(execution)
        return preview["content"] if preview["exists"] else None

    async def _resolve_automatic(self, terminal: TerminalSession, execution: dict, task: dict):
        """Complete a finished automatic task, or pause the chain."""

        content = self._read_result(execution)
        status, note = wf.parse_result_status(content)
        clean_exit = terminal.auto_finish or (terminal.exit_code == 0 and not terminal.stop_requested)

        risk_stop = wf.risk_stop_reason(task, content) if status == "COMPLETE" and clean_exit else None

        if risk_stop:
            # The task stays open, so dependants remain blocked until the
            # human accepts the result or sends it back.
            reason = risk_stop
        elif status == "COMPLETE" and clean_exit:
            summary = (content or "").strip()
            if len(summary) > 7900:
                summary = summary[:7900] + "\n…(truncated; full text in RESULT.md)"
            try:
                await self.submit(task["task_id"], summary, actor="beta-leonis-auto")
                return
            except ExecutionError as exc:
                reason = f"Automatic completion of {task['task_id']} failed: {exc.detail}"
        elif terminal.stop_requested and not terminal.auto_finish:
            reason = f"You stopped {task['task_id']} during automatic execution. Review it, then resume the chain."
        elif status in {"BLOCKED", "FAILED"}:
            reason = f"{task['task_id']} reported {status}" + (f": {note}" if note else ".")
        elif content is None:
            reason = f"{task['task_id']} ended without writing RESULT.md (exit code {terminal.exit_code})."
        else:
            reason = (
                f"{task['task_id']} ended without 'BETA-LEONIS-STATUS: COMPLETE' in RESULT.md "
                f"(exit code {terminal.exit_code})."
            )

        try:
            await self.task_queue.set_auto_pause(task["plan_id"], reason, actor="beta-leonis-auto")
        except (LookupError, PermissionError):
            logger.exception("Unable to pause automatic chain for %s", task["plan_id"])

    # ---------------------------------------------------------
    # Human decisions
    # ---------------------------------------------------------

    async def _current_attempt(self, task_id: str) -> tuple[dict, dict]:
        task = await self.task_queue.get_task(task_id)

        if task is None:
            raise ExecutionError(404, "Task not found.")

        if task["status"] != TaskStatus.RUNNING.value:
            raise ExecutionError(409, f"Task is {task['status']}; only running tasks can be resolved.")

        executions = await self.task_queue.get_executions(task_id=task_id, limit=1)

        if not executions or executions[0]["status"] not in {"running", "awaiting_review"}:
            raise ExecutionError(409, "No active execution attempt for this task.")

        if self.terminals.active_for("execution", task_id) is not None:
            raise ExecutionError(409, "Claude Code is still running. Stop the session before resolving the task.")

        return task, executions[0]

    async def submit(self, task_id: str, result_summary: str, actor: str = "owner") -> dict:
        validate_task_id(task_id)
        await self._guard_managed(task_id)
        from beta_leonis.integrations.claude_cli import utc_now

        async with self._lock:
            task, execution = await self._current_attempt(task_id)

            await self.task_queue.add_event(
                task["plan_id"],
                "task_result_submitted",
                task_id=task_id,
                actor=actor,
                details={
                    "execution_id": execution["execution_id"],
                    "result_summary": result_summary[:2000],
                },
            )

            try:
                updated = await self.task_queue.complete_task(
                    task_id=task_id,
                    result_summary=result_summary,
                    workspace=execution["workspace"],
                )
            except ValueError as exc:
                raise ExecutionError(409, str(exc)) from exc

            await self.task_queue.update_execution(
                execution["execution_id"],
                status="completed",
                result_summary=result_summary,
                finished_at=execution["finished_at"] or utc_now(),
            )

            unlocked = [
                item["task_id"]
                for item in updated
                if item["status"] == TaskStatus.QUEUED.value
                and task_id in item["depends_on"]
            ]

            return {
                "task": await self.task_queue.get_task(task_id),
                "unlocked_tasks": unlocked,
            }

    async def fail(self, task_id: str, reason: str) -> dict:
        validate_task_id(task_id)
        await self._guard_managed(task_id)
        from beta_leonis.integrations.claude_cli import utc_now

        async with self._lock:
            _task, execution = await self._current_attempt(task_id)

            try:
                updated = await self.task_queue.fail_task(task_id, f"Marked failed by reviewer: {reason}")
            except ValueError as exc:
                raise ExecutionError(409, str(exc)) from exc

            await self.task_queue.update_execution(
                execution["execution_id"],
                status="failed",
                error=reason[:2000],
                finished_at=execution["finished_at"] or utc_now(),
            )

            return {"task": updated}

    async def cancel(self, task_id: str, reason: str) -> dict:
        validate_task_id(task_id)
        await self._guard_managed(task_id)
        from beta_leonis.integrations.claude_cli import utc_now

        terminal = self.terminals.active_for("execution", task_id)
        if terminal is not None:
            await self.terminals.stop(terminal.session_id)

        async with self._lock:
            task = await self.task_queue.get_task(task_id)

            if task is None:
                raise ExecutionError(404, "Task not found.")

            executions = await self.task_queue.get_executions(task_id=task_id, limit=1)
            execution = executions[0] if executions else None

            if task["status"] == TaskStatus.RUNNING.value:
                try:
                    updated = await self.task_queue.cancel_running_task(task_id, reason)
                except ValueError as exc:
                    raise ExecutionError(409, str(exc)) from exc
            elif execution is not None and execution["status"] == "prepared":
                updated = task
                await self.task_queue.add_event(
                    task["plan_id"],
                    "task_execution_discarded",
                    task_id=task_id,
                    actor="owner",
                    details={"execution_id": execution["execution_id"], "reason": reason[:500]},
                )
            else:
                raise ExecutionError(409, "There is no execution to cancel for this task.")

            if execution is not None and execution["status"] in {"prepared", "running", "awaiting_review"}:
                await self.task_queue.update_execution(
                    execution["execution_id"],
                    status="cancelled",
                    error=reason[:1000],
                    finished_at=utc_now(),
                )

            return {"task": updated}

    async def retry(self, task_id: str) -> dict:
        validate_task_id(task_id)
        await self._guard_managed(task_id)

        async with self._lock:
            try:
                task = await self.task_queue.retry_task(task_id)
            except LookupError as exc:
                raise ExecutionError(404, str(exc)) from exc
            except PermissionError as exc:
                raise ExecutionError(403, str(exc)) from exc
            except ValueError as exc:
                raise ExecutionError(409, str(exc)) from exc

            return {"task": task}
