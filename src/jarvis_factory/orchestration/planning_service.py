"""Planning sessions: Plan Builder → Claude Code → plan.json → import."""

from __future__ import annotations

import asyncio
import json
import logging

from pathlib import Path
from uuid import UUID, uuid4

from jarvis_factory.agents.cli_policies import (
    PLANNING_INITIAL_PROMPT,
    PLANNING_POLICY,
    PLANNING_SYSTEM_APPEND,
)
from jarvis_factory.agents.workspace_manager import WorkspaceManager
from jarvis_factory.integrations.claude_cli import (
    TerminalSession,
    TerminalSessionManager,
)
from jarvis_factory.memory.task_queue import PlanAlreadyImported, TaskQueueStore
from jarvis_factory.orchestration.models import TaskStatus
from jarvis_factory.orchestration.planner import TaskPlanner


logger = logging.getLogger("jarvis.planning")

MAX_PLAN_BYTES = 1_000_000

# Persisted planning statuses.
AWAITING_CLAUDE = "awaiting_claude"
PLANNING_IN_PROGRESS = "planning_in_progress"
PLAN_READY = "plan_ready"
IMPORTING = "importing"
IMPORTED = "imported"
FAILED = "failed"


class PlanningError(Exception):
    """Error with an HTTP status code for the API layer."""

    def __init__(self, status_code: int, detail):
        super().__init__(str(detail))
        self.status_code = status_code
        self.detail = detail


def normalize_planning_id(value: str) -> str:
    try:
        return UUID(str(value)).hex
    except (ValueError, AttributeError, TypeError) as exc:
        raise PlanningError(422, "Invalid planning ID.") from exc


def namespace_task_ids(plan, planning_id: str):
    """Prefix task IDs with the planning ID to keep them globally unique."""

    prefix = planning_id[:8] + "-"
    mapping = {task.task_id: prefix + task.task_id for task in plan.tasks}

    for task in plan.tasks:
        task.task_id = mapping[task.task_id]
        task.depends_on = [mapping[dep] for dep in task.depends_on]

    return plan


class PlanningService:
    def __init__(
        self,
        task_queue: TaskQueueStore,
        planner: TaskPlanner,
        terminals: TerminalSessionManager,
        workspace_manager_factory=WorkspaceManager,
        workflow_mode: str = "gated_auto",
    ):
        self.task_queue = task_queue
        self.planner = planner
        self.terminals = terminals
        self.workspace_manager_factory = workspace_manager_factory
        # Workflow assigned to plans imported from now on.
        self.workflow_mode = workflow_mode
        self._import_lock = asyncio.Lock()

    # ---------------------------------------------------------
    # Workspace helpers
    # ---------------------------------------------------------

    def _workspace(self, planning_id: str, create: bool = False) -> Path:
        manager = self.workspace_manager_factory()
        name = f"planning-{planning_id}"

        try:
            return manager.create(name) if create else manager.resolve_existing(name)
        except LookupError as exc:
            raise PlanningError(404, "Planning workspace not found.") from exc
        except (PermissionError, RuntimeError) as exc:
            raise PlanningError(403, "Planning workspace failed validation.") from exc

    def _plan_file(self, planning_id: str) -> Path:
        workspace = self._workspace(planning_id)
        manager = self.workspace_manager_factory()

        try:
            return manager.safe_file(workspace, "plan.json")
        except PermissionError as exc:
            raise PlanningError(403, "plan.json failed validation.") from exc

    def _read_plan_file(self, planning_id: str) -> str:
        path = self._plan_file(planning_id)

        if not path.is_file():
            raise PlanningError(404, "plan.json was not found in the planning workspace.")

        if path.stat().st_size > MAX_PLAN_BYTES:
            raise PlanningError(413, "plan.json exceeds the permitted size.")

        return path.read_text(encoding="utf-8", errors="replace")

    def _plan_file_info(self, planning_id: str) -> dict:
        try:
            path = self._plan_file(planning_id)
        except PlanningError:
            return {"exists": False, "size": None, "modified_at": None}

        if not path.is_file():
            return {"exists": False, "size": None, "modified_at": None}

        stat = path.stat()

        from datetime import datetime, timezone

        return {
            "exists": True,
            "size": stat.st_size,
            "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
        }

    # ---------------------------------------------------------
    # Prepare
    # ---------------------------------------------------------

    async def prepare(self, objective: str, details: dict) -> dict:
        objective = objective.strip()

        if len(objective) < 5:
            raise PlanningError(422, "Objective must contain at least 5 characters.")

        planning_id = uuid4().hex
        workspace = self._workspace(planning_id, create=True)

        handoff_prompt = self.planner.build_handoff_prompt(objective, details)

        instruction_file = workspace / "CLAUDE_TASK.md"
        instruction_file.write_text(handoff_prompt, encoding="utf-8")
        output_file = workspace / "plan.json"

        await self.task_queue.create_planning_session(
            planning_id=planning_id,
            objective=objective,
            project_name=details.get("project_name"),
            project_details=details,
            workspace=str(workspace),
            instruction_file=str(instruction_file),
            expected_output_file=str(output_file),
        )

        logger.info("Claude planning handoff prepared: %s", planning_id)

        return {
            "planning_id": planning_id,
            "objective": objective,
            "project_name": details.get("project_name"),
            "project_details": details,
            "status": AWAITING_CLAUDE,
            "workspace": str(workspace),
            "instruction_file": str(instruction_file),
            "expected_output_file": str(output_file),
            "launch_command": self.manual_launch_command(workspace),
            "message": (
                "Planning workspace prepared. Start the interactive Claude Code "
                "session from the dashboard, or run the launch command in a terminal."
            ),
        }

    def manual_launch_command(self, workspace: Path) -> str:
        import shlex

        executable = self.terminals.cli.executable or "claude"
        return (
            f"cd {shlex.quote(str(workspace))} && "
            f"{shlex.quote(str(executable))} {shlex.quote(PLANNING_INITIAL_PROMPT)}"
        )

    # ---------------------------------------------------------
    # Status
    # ---------------------------------------------------------

    async def status(self, planning_id: str) -> dict:
        planning_id = normalize_planning_id(planning_id)
        session = await self.task_queue.get_planning_session(planning_id)

        if session is None:
            raise PlanningError(404, "Planning session not found.")

        session = await self._reconcile(session)
        plan = await self.task_queue.get_plan(planning_id)
        terminal = self.terminals.latest_for("planning", planning_id)

        return {
            **session,
            "plan_status": plan["status"] if plan else None,
            "plan_file": self._plan_file_info(planning_id),
            "terminal": terminal.public() if terminal else None,
            "launch_command": self.manual_launch_command(Path(session["workspace"])),
        }

    async def _reconcile(self, session: dict) -> dict:
        """Derive the live planning status from real state."""

        planning_id = session["planning_id"]
        current = session["status"]

        if current in {IMPORTED, IMPORTING}:
            return session

        terminal = self.terminals.active_for("planning", planning_id)
        has_plan = self._plan_file_info(planning_id)["exists"]

        if terminal is not None:
            target = PLANNING_IN_PROGRESS
        elif current == FAILED:
            return session
        elif has_plan:
            target = PLAN_READY
        else:
            target = AWAITING_CLAUDE

        if target == current:
            return session

        event = "plan_generated" if target == PLAN_READY else None

        return await self.task_queue.update_planning_status(
            planning_id,
            target,
            event_type=event,
        )

    async def preview(self, planning_id: str) -> dict:
        planning_id = normalize_planning_id(planning_id)
        session = await self.task_queue.get_planning_session(planning_id)

        if session is None:
            raise PlanningError(404, "Planning session not found.")

        info = self._plan_file_info(planning_id)

        if not info["exists"]:
            return {"plan_file": info, "valid": False, "errors": ["plan.json has not been generated yet."], "tasks": []}

        content = self._read_plan_file(planning_id)
        analysis = self.planner.analyze_plan_json(session["objective"], content)

        return {"plan_file": info, **analysis}

    # ---------------------------------------------------------
    # Interactive Claude Code session
    # ---------------------------------------------------------

    async def start_session(self, planning_id: str) -> dict:
        planning_id = normalize_planning_id(planning_id)
        session = await self.task_queue.get_planning_session(planning_id)

        if session is None:
            raise PlanningError(404, "Planning session not found.")

        if session["status"] in {IMPORTED, IMPORTING}:
            raise PlanningError(409, "This plan has already been imported.")

        workspace = self._workspace(planning_id)

        args = PLANNING_POLICY.build_args(
            PLANNING_INITIAL_PROMPT,
            PLANNING_SYSTEM_APPEND,
        )

        try:
            terminal = await self.terminals.start(
                kind="planning",
                ref_id=planning_id,
                plan_id=planning_id,
                workspace=workspace,
                args=args,
                on_exit=self._on_session_exit,
                on_first_output=self._on_first_output,
            )
        except ValueError as exc:
            raise PlanningError(409, str(exc)) from exc
        except LookupError as exc:
            raise PlanningError(404, str(exc)) from exc
        except RuntimeError as exc:
            raise PlanningError(503, str(exc)) from exc

        await self.task_queue.update_planning_status(
            planning_id,
            PLANNING_IN_PROGRESS,
            event_type="planning_session_started",
            details={"terminal_session_id": terminal.session_id, "pid": terminal.pid},
            actor="owner",
        )

        return terminal.public()

    async def _on_first_output(self, terminal: TerminalSession):
        await self.task_queue.add_event(
            terminal.plan_id,
            "claude_connected",
            details={
                "terminal_session_id": terminal.session_id,
                "session_kind": "planning",
            },
        )

    async def _on_session_exit(self, terminal: TerminalSession):
        session = await self.task_queue.get_planning_session(terminal.ref_id)

        if session is None or session["status"] in {IMPORTED, IMPORTING}:
            return

        await self.task_queue.add_event(
            terminal.plan_id,
            "planning_session_ended",
            details={
                "terminal_session_id": terminal.session_id,
                "exit_code": terminal.exit_code,
                "stopped_by_user": terminal.stop_requested,
            },
        )

        await self._reconcile(session)

    # ---------------------------------------------------------
    # Import
    # ---------------------------------------------------------

    async def import_plan(self, graph, planning_id: str, objective: str | None, plan_json):
        """Validate plan.json and persist it into the task queue + LangGraph."""

        planning_id = normalize_planning_id(planning_id)

        async with self._import_lock:
            session = await self.task_queue.get_planning_session(planning_id)
            existing_plan = await self.task_queue.get_plan(planning_id)

            if existing_plan is not None and existing_plan["status"] != TaskStatus.DRAFT.value:
                raise PlanningError(409, "This plan has already been imported.")

            if session is not None:
                objective = session["objective"]
            elif not isinstance(objective, str) or len(objective.strip()) < 5:
                raise PlanningError(422, "A valid objective is required.")

            objective = objective.strip()

            if session is not None and self.terminals.active_for("planning", planning_id):
                raise PlanningError(
                    409,
                    "Claude Code is still running for this plan. Stop the session before importing.",
                )

            if plan_json is None:
                if session is None:
                    # Legacy handoff without a persisted session.
                    self._workspace(planning_id, create=True)
                content = self._read_plan_file(planning_id)
            elif isinstance(plan_json, dict):
                content = json.dumps(plan_json)
            elif isinstance(plan_json, str):
                content = plan_json
            else:
                raise PlanningError(422, "plan_json must be a JSON object or string.")

            if len(content) > MAX_PLAN_BYTES:
                raise PlanningError(413, "Plan content exceeds the permitted size.")

            if session is not None:
                await self.task_queue.update_planning_status(planning_id, IMPORTING)

            try:
                analysis = self.planner.analyze_plan_json(objective, content)

                if not analysis["valid"]:
                    raise PlanningError(
                        422,
                        {
                            "message": "plan.json failed validation. The file has been preserved for correction.",
                            "errors": analysis["errors"],
                        },
                    )

                plan = self.planner.create_plan_from_json(objective=objective, response=content)
                plan.plan_id = planning_id
                namespace_task_ids(plan, planning_id)

                project_name = session["project_name"] if session else None

                try:
                    await self.task_queue.create_plan(
                        plan,
                        project_name=project_name,
                        workflow_mode=self.workflow_mode,
                    )
                except PlanAlreadyImported as exc:
                    raise PlanningError(409, str(exc)) from exc
                except ValueError as exc:
                    raise PlanningError(422, {"message": str(exc), "errors": [str(exc)]}) from exc

                config = {"configurable": {"thread_id": planning_id}}

                try:
                    await graph.ainvoke(
                        {
                            "run_id": planning_id,
                            "objective": objective,
                            "plan": plan.model_dump(mode="json"),
                        },
                        config,
                    )
                except Exception as exc:
                    logger.exception("Workflow start failed for %s", planning_id)
                    await self.task_queue.revert_import(planning_id, f"Workflow start failed: {type(exc).__name__}")
                    raise PlanningError(500, "Unable to start the approval workflow for this plan.") from exc

                if session is not None:
                    await self.task_queue.update_planning_status(
                        planning_id,
                        IMPORTED,
                        event_type="planning_completed",
                        details={"task_count": len(plan.tasks)},
                    )

                logger.info("Claude plan imported successfully: %s", planning_id)

                return await graph.aget_state(config)

            except PlanningError as exc:
                if session is not None:
                    detail = exc.detail
                    message = (
                        "; ".join(detail.get("errors", [])) or detail.get("message")
                        if isinstance(detail, dict)
                        else str(detail)
                    )
                    await self.task_queue.update_planning_status(
                        planning_id,
                        FAILED,
                        last_error=message,
                        event_type="plan_import_failed",
                        details={"error": (message or "")[:500]},
                    )
                raise

            except Exception as exc:
                if session is not None:
                    await self.task_queue.update_planning_status(
                        planning_id,
                        FAILED,
                        last_error=f"Unexpected import error: {type(exc).__name__}",
                        event_type="plan_import_failed",
                        details={"error": type(exc).__name__},
                    )
                raise
