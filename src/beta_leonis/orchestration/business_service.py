"""Business-first planning and requirements engineering workflow.

Flow (two human approval gates):

1. Business intake and iterative refinement — a headless Claude Code
   conversation (no tools) asks clarifying questions and produces
   versioned business-level plans.
2. Business Plan Approval (gate 1) — creates the Beta Leonis plan with a
   standard engineering task chain, approves it, and dispatches the
   Product Manager.
3. The Product Manager generates the software requirements
   specification (headless, no tools); the user reviews and refines it.
4. Requirements Approval (gate 2) — writes the approved artifacts into
   the project workspace, completes the Product Manager task and hands
   over to the existing automatic chain (Solution Architect first).
   DevOps tasks stay manual.

Every transition is persisted (see BusinessStore) and enforced here; the
browser never decides an approval.
"""

from __future__ import annotations

import asyncio
import json
import logging

from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from langgraph.types import Command

from beta_leonis.agents.workspace_manager import WorkspaceManager
from beta_leonis.integrations.claude_headless import HeadlessClaudeRunner, HeadlessError
from beta_leonis.memory.business_store import BusinessStore, StateConflict
from beta_leonis.orchestration import business_models as bm
from beta_leonis.orchestration import business_prompts as prompts
from beta_leonis.orchestration import workflow_policy as wf
from beta_leonis.orchestration.requirements_approval import record_approval
from beta_leonis.orchestration.models import PlannedTask, RiskLevel, TaskPlan, TaskStatus


logger = logging.getLogger("beta_leonis.business")

MAX_MESSAGE_CHARS = 8000

STAGES = [
    ("business_intake", "Business intake"),
    ("refinement_in_progress", "Refinement in progress"),
    ("awaiting_business_plan_approval", "Awaiting business plan approval"),
    ("product_manager_working", "Product Manager working"),
    ("requirements_ready", "Requirements ready"),
    ("awaiting_requirements_approval", "Awaiting requirements approval"),
    ("solution_architect_ready", "Solution Architect ready"),
    ("autonomous_engineering_active", "Autonomous engineering active"),
    ("completed", "Completed"),
]
STAGE_INDEX = {key: index for index, (key, _label) in enumerate(STAGES)}

# Engineering task chain created when a business plan is approved.
TASK_TEMPLATE = [
    ("req", "Software requirements specification", "product_manager", [], RiskLevel.LOW,
     "Convert the approved business plan into the software requirements specification (functional and "
     "non-functional requirements, user stories, acceptance criteria, workflows, traceability). Generated in the "
     "Beta Leonis Requirements Review Center and completed when the human approves the requirements."),
    ("arch", "Solution architecture", "solution_architect", ["req"], RiskLevel.MEDIUM,
     "Design the solution architecture from the approved business plan and requirements: technology stack, "
     "components, data model, APIs, security and the implementation plan. Document decisions in docs/architecture/."),
    ("impl", "Implement the application", "developer", ["arch"], RiskLevel.HIGH,
     "Implement the application according to the approved requirements and the architecture, with unit tests."),
    ("review", "Code review", "code_reviewer", ["impl"], RiskLevel.MEDIUM,
     "Review the implementation against the approved requirements for correctness, security and maintainability."),
    ("qa", "Quality assurance", "qa_engineer", ["impl"], RiskLevel.MEDIUM,
     "Derive the test plan from the approved acceptance criteria, write and run automated tests, report results."),
    ("ops", "Build and delivery configuration", "devops_engineer", ["review", "qa"], RiskLevel.HIGH,
     "Prepare build, container and CI configuration and deployment documentation. Never deploy externally."),
]


class BusinessWorkflowError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _plain(text: str, limit: int = MAX_MESSAGE_CHARS) -> str:
    value = (text or "").strip()
    if not value:
        raise BusinessWorkflowError(422, "Message cannot be empty.")
    if len(value) > limit:
        raise BusinessWorkflowError(422, f"Message is too long (maximum {limit} characters).")
    return value


class BusinessWorkflowService:
    def __init__(
        self,
        *,
        store: BusinessStore,
        task_queue,
        runner: HeadlessClaudeRunner,
        get_graph: Callable[[], Any],
        decision_lock: asyncio.Lock,
        get_auto_chain: Callable[[], Any] | None = None,
        project_workspace: Callable[[str], Path],
        workspace_manager_factory: Callable[[], WorkspaceManager] = WorkspaceManager,
        business_timeout: float = 300.0,
        requirements_timeout: float = 900.0,
    ):
        self.store = store
        self.task_queue = task_queue
        self.runner = runner
        self.get_graph = get_graph
        self.decision_lock = decision_lock
        self.get_auto_chain = get_auto_chain or (lambda: None)
        self.project_workspace = project_workspace
        self.workspace_manager_factory = workspace_manager_factory
        self.business_timeout = business_timeout
        self.requirements_timeout = requirements_timeout
        self._jobs: set[asyncio.Task] = set()

    # ------------------------------------------------------------------
    # Background jobs
    # ------------------------------------------------------------------

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)

    async def wait_idle(self, timeout: float = 30.0) -> None:
        """Test helper: wait for running background jobs."""

        deadline = asyncio.get_running_loop().time() + timeout
        while self._jobs and asyncio.get_running_loop().time() < deadline:
            await asyncio.wait(list(self._jobs), timeout=0.1)

    async def shutdown(self) -> None:
        for task in list(self._jobs):
            task.cancel()
        if self._jobs:
            await asyncio.gather(*self._jobs, return_exceptions=True)

    async def recover(self) -> int:
        count = await self.store.recover_interrupted_jobs()
        if count:
            logger.warning("Marked %s interrupted business/requirements job(s) as failed", count)
        return count

    # ------------------------------------------------------------------
    # Stage 1: intake and refinement
    # ------------------------------------------------------------------

    async def create(self, request_text: str, title: str | None = None) -> dict:
        text = _plain(request_text)
        if len(text) < 10:
            raise BusinessWorkflowError(422, "Describe the business need in at least 10 characters.")
        business_plan_id = uuid4().hex
        manager = self.workspace_manager_factory()
        workspace = manager.create(f"business-{business_plan_id}")
        name = (title or "").strip()[:120] or (text[:60] + ("…" if len(text) > 60 else ""))
        await self.store.create_business_plan(
            business_plan_id=business_plan_id, title=name, initial_request=text, workspace=str(workspace)
        )
        await self.store.claim_job(
            "business_plans", business_plan_id, job_kind="turn", job_input={"force_plan": False},
            allow_states=("intake",),
        )
        self._spawn(self._run_business_turn(business_plan_id))
        return await self.business_detail(business_plan_id)

    async def send_message(
        self,
        business_plan_id: str,
        text: str | None,
        *,
        kind: str = "message",
        force_plan: bool = False,
        edits: list[str] | None = None,
    ) -> dict:
        await self._business_or_404(business_plan_id)
        edits = [e.strip()[:500] for e in (edits or []) if e and e.strip()][:30]
        body = (text or "").strip()
        if edits:
            body = (body + "\n\n" if body else "") + "Requested edits:\n" + "\n".join(f"- {e}" for e in edits)
        if not body and force_plan:
            body = "Please generate the business plan now with the information you have."
        body = _plain(body)
        try:
            await self.store.start_user_turn(
                business_plan_id, kind=kind, content=body, details={"edits": edits, "force_plan": force_plan},
                job_kind="turn", job_input={"force_plan": force_plan},
            )
        except StateConflict as exc:
            raise BusinessWorkflowError(409, str(exc)) from exc
        self._spawn(self._run_business_turn(business_plan_id))
        return await self.business_detail(business_plan_id)

    async def request_business_changes(self, business_plan_id: str, comment: str) -> dict:
        business = await self._business_or_404(business_plan_id)
        comment = _plain(comment, 4000)
        if business["status"] == "approved":
            raise BusinessWorkflowError(409, "This business plan is already approved.")
        await self.store.record_business_changes_requested(business_plan_id, business["current_version"], comment)
        return await self.send_message(business_plan_id, comment, kind="feedback")

    async def retry_business(self, business_plan_id: str) -> dict:
        business = await self._business_or_404(business_plan_id)
        if business["job_status"] != "failed":
            raise BusinessWorkflowError(409, "There is nothing to retry.")
        try:
            await self.store.claim_job(
                "business_plans", business_plan_id, job_kind="turn",
                job_input=business.get("job_input") or {"force_plan": False}, allow_states=("intake", "refining"),
            )
        except StateConflict as exc:
            raise BusinessWorkflowError(409, str(exc)) from exc
        self._spawn(self._run_business_turn(business_plan_id))
        return await self.business_detail(business_plan_id)

    async def _run_business_turn(self, business_plan_id: str) -> None:
        try:
            business = await self.store.get_business_plan(business_plan_id)
            messages = await self.store.list_messages(business_plan_id)
            current = (
                await self.store.get_plan_version(business_plan_id, business["current_version"])
                if business["current_version"]
                else None
            )
            force_plan = bool((business.get("job_input") or {}).get("force_plan"))
            prompt = prompts.business_turn_prompt(
                messages=messages,
                current_plan=current["plan"] if current else None,
                current_version=business["current_version"],
                force_plan=force_plan,
            )
            turn = await self.runner.run_model(
                prompt, bm.BusinessAssistantTurn, system_prompt=prompts.BUSINESS_SYSTEM,
                cwd=Path(business["workspace"]), timeout=self.business_timeout,
            )
            if force_plan and turn.plan is None:
                raise HeadlessError("Claude Code did not return a plan although one was requested. Retry.")

            last_user = next((m for m in reversed(messages) if m["role"] == "user"), None)
            await self.store.add_message(
                business_plan_id, "assistant", "questions" if turn.questions and not turn.plan else "message",
                turn.reply, {"questions": [q.model_dump() for q in turn.questions],
                             "change_summary": turn.change_summary},
            )
            if turn.plan is not None:
                plan = turn.plan.model_dump(mode="json")
                changes = bm.diff_business_plans(current["plan"] if current else None, plan)
                version = await self.store.add_plan_version(
                    business_plan_id, plan=plan, change_summary=turn.change_summary, changes=changes,
                    source_message_id=last_user["message_id"] if last_user else None,
                )
                await self.store.add_message(
                    business_plan_id, "system", "plan_version",
                    f"Business plan version {version} is ready for review.",
                    {"version": version, "change_count": len(changes)},
                )
            await self.store.finish_job("business_plans", business_plan_id)
        except asyncio.CancelledError:
            await self._safe_finish("business_plans", business_plan_id, "Cancelled because Beta Leonis stopped. Retry.")
            raise
        except (HeadlessError, Exception) as exc:  # noqa: BLE001 - every failure is reported to the user
            message = str(exc) if isinstance(exc, HeadlessError) else f"Unexpected error: {type(exc).__name__}"
            if not isinstance(exc, HeadlessError):
                logger.exception("Business planning turn failed for %s", business_plan_id)
            await self._safe_finish("business_plans", business_plan_id, message)
            try:
                await self.store.add_message(business_plan_id, "system", "error", message, {})
            except Exception:  # noqa: BLE001
                pass

    async def _safe_finish(self, table: str, key: str, error: str) -> None:
        try:
            await self.store.finish_job(table, key, error=error)
        except Exception:  # noqa: BLE001
            logger.exception("Could not record job failure for %s %s", table, key)

    # ------------------------------------------------------------------
    # Gate 1: business plan approval
    # ------------------------------------------------------------------

    async def approve_business_plan(self, business_plan_id: str, version: int, comment: str | None) -> dict:
        await self._business_or_404(business_plan_id)
        comment = (comment or "").strip()[:2000] or None

        async with self.decision_lock:
            try:
                result = await self.store.approve_business_plan(business_plan_id, version=version, comment=comment)
            except StateConflict as exc:
                raise BusinessWorkflowError(409, str(exc)) from exc

            business = result["business_plan"]
            try:
                plan_id = await self._ensure_engineering_plan(business, result["plan"], version, comment)
            except Exception as exc:
                logger.exception("Could not create the engineering plan for %s", business_plan_id)
                await self.store.revert_business_approval(
                    business_plan_id, result["approval_id"], f"Approval could not be completed: {type(exc).__name__}"
                )
                raise BusinessWorkflowError(500, "The approval could not be completed. Nothing was dispatched; try again.") from exc

            await self._write_business_artifacts(plan_id, result["plan"], version, business["approved_at"])
            await self.task_queue.add_event(
                plan_id, "business_plan_approved", actor="owner",
                details={"business_plan_id": business_plan_id, "version": version, "comment": comment},
            )
            await self._dispatch_requirements(business_plan_id, plan_id, version)

        return await self.business_detail(business_plan_id)

    async def _ensure_engineering_plan(self, business: dict, plan_content: dict, version: int, comment: str | None) -> str:
        """Create and approve the Beta Leonis plan once (re-approvals reuse it)."""

        plan_id = business["plan_id"] or business["business_plan_id"]
        if business["plan_id"] and await self.task_queue.get_plan(plan_id):
            return plan_id

        context = plan_content.get("business_context", {})
        objective = (
            context.get("business_objective") or context.get("problem_statement") or business["initial_request"]
        ).strip()[:2000] or business["title"]
        prefix = plan_id[:8]
        tasks = [
            PlannedTask(
                task_id=f"{prefix}-{key}",
                title=title,
                description=description,
                assigned_agent_id=agent,
                depends_on=[f"{prefix}-{dep}" for dep in deps],
                risk_level=risk,
            )
            for key, title, agent, deps, risk, description in TASK_TEMPLATE
        ]
        plan = TaskPlan(plan_id=plan_id, objective=objective, tasks=tasks)
        graph = self.get_graph()
        config = {"configurable": {"thread_id": plan_id}}

        await self.task_queue.create_plan(
            plan, project_name=(plan_content.get("title") or business["title"])[:120],
            workflow_mode=wf.WORKFLOW_BUSINESS,
        )
        try:
            await graph.ainvoke({"run_id": plan_id, "objective": objective, "plan": plan.model_dump(mode="json")}, config)
            decision = {
                "approved": True,
                "comment": f"Business plan version {version} approved" + (f": {comment}" if comment else ""),
            }
            await graph.ainvoke(Command(resume=decision), config)
            await self.task_queue.apply_decision(plan_id=plan_id, approved=True, comment=decision["comment"], actor="owner")
        except Exception:
            try:
                await self.task_queue.delete_plan(plan_id)
                await graph.checkpointer.adelete_thread(plan_id)
            except Exception:  # noqa: BLE001
                logger.exception("Cleanup after failed plan creation for %s", plan_id)
            raise

        await self.store.link_plan(business["business_plan_id"], plan_id)
        await self.store.set_plan_requirements_status(plan_id, "in_progress")
        return plan_id

    def _workspace(self, plan_id: str) -> Path:
        return self.project_workspace(plan_id)

    def _write(self, directory: Path, name: str, content: str) -> str:
        manager = self.workspace_manager_factory()
        path = manager.safe_file(directory, name)
        path.write_text(content, encoding="utf-8")
        return str(path)

    async def _write_business_artifacts(self, plan_id: str, plan: dict, version: int, approved_at: str | None) -> None:
        manager = self.workspace_manager_factory()
        workspace = self._workspace(plan_id)
        directory = manager.subdirectory(workspace, ".beta-leonis", "business-plan", f"v{version}")
        self._write(directory, "business_plan.json", json.dumps(plan, indent=2))
        self._write(directory, "BUSINESS_PLAN.md", bm.render_business_plan_markdown(plan, version, approved_at))

    # ------------------------------------------------------------------
    # Stage 2: Product Manager requirements
    # ------------------------------------------------------------------

    async def _dispatch_requirements(self, business_plan_id: str, plan_id: str, business_version: int) -> None:
        tasks = await self.task_queue.get_tasks(plan_id=plan_id, limit=500)
        pm_task = next((t for t in tasks if t["assigned_agent_id"] == wf.REQUIREMENTS_AGENT), None)
        architect = next((t for t in tasks if t["assigned_agent_id"] == "solution_architect"), None)
        if pm_task is None:
            raise BusinessWorkflowError(500, "The plan has no Product Manager task.")

        spec, created = await self.store.create_requirements(
            business_plan_id=business_plan_id, plan_id=plan_id, pm_task_id=pm_task["task_id"],
            architect_task_id=architect["task_id"] if architect else None,
        )
        if created:
            await self._start_pm_execution(plan_id, pm_task)

        reason = None if created else f"The business plan was revised and version {business_version} re-approved."
        try:
            await self.store.claim_job(
                "requirements_specs", spec["requirements_id"], job_kind="generate",
                job_input={"business_version": business_version, "reason": reason},
                allow_states=("generating", "ready"),
            )
        except StateConflict as exc:
            raise BusinessWorkflowError(409, str(exc)) from exc

        await self.store.set_plan_requirements_status(plan_id, "in_progress")
        await self.task_queue.add_event(
            plan_id, "requirements_generation_started", task_id=pm_task["task_id"], actor="beta-leonis",
            details={"business_plan_version": business_version, "mode": "headless"},
        )
        self._spawn(self._run_requirements(spec["requirements_id"]))

    async def _start_pm_execution(self, plan_id: str, pm_task: dict) -> None:
        from beta_leonis.integrations.claude_cli import utc_now

        try:
            await self.task_queue.claim_task(pm_task["task_id"], wf.REQUIREMENTS_AGENT)
        except (ValueError, PermissionError, LookupError) as exc:
            # Already running (e.g. after a restart) is fine; anything else is logged.
            logger.warning("Product Manager task %s not claimed: %s", pm_task["task_id"], exc)
            return

        manager = self.workspace_manager_factory()
        workspace = self._workspace(plan_id)
        task_dir = manager.subdirectory(workspace, ".beta-leonis", "tasks", pm_task["task_id"])
        instruction = self._write(
            task_dir, "TASK.md",
            f"# Beta Leonis Task — {pm_task['title']}\n\nThe Product Manager generates the software requirements "
            "specification headlessly from the approved business plan. Versions are kept in "
            "`.beta-leonis/requirements/`. The human reviews them in the Requirements Review Center; approval "
            "writes the approved package to `.beta-leonis/approved/` and completes this task.\n",
        )
        execution = await self.task_queue.create_execution(
            execution_id=uuid4().hex, task_id=pm_task["task_id"], plan_id=plan_id,
            agent_id=wf.REQUIREMENTS_AGENT, attempt=pm_task["attempt_count"] + 1, workspace=str(workspace),
            instruction_file=instruction, result_file=str(task_dir / "RESULT.md"), mode="headless",
        )
        await self.task_queue.update_execution(execution["execution_id"], status="running", started_at=utc_now())

    async def send_requirements_feedback(self, requirements_id: str, feedback: str, *, decision: bool = False) -> dict:
        spec = await self._spec_or_404(requirements_id)
        feedback = _plain(feedback, 4000)
        business = await self.store.get_business_plan(spec["business_plan_id"])
        if business["status"] != "approved":
            raise BusinessWorkflowError(409, "The business plan is being refined. Re-approve it before revising requirements.")
        if spec["status"] == "approved":
            raise BusinessWorkflowError(409, "These requirements are already approved.")
        try:
            await self.store.claim_job(
                "requirements_specs", requirements_id, job_kind="revise", job_input={"feedback": feedback},
                allow_states=("ready",),
            )
        except StateConflict as exc:
            raise BusinessWorkflowError(409, str(exc)) from exc
        if decision:
            await self.store.record_requirements_changes_requested(
                requirements_id, version=spec["current_version"], business_plan_id=spec["business_plan_id"],
                comment=feedback,
            )
        await self.store.set_pending_scope_change(requirements_id, None)
        await self.store.set_plan_requirements_status(spec["plan_id"], "in_progress")
        await self.task_queue.add_event(
            spec["plan_id"], "requirements_changes_requested", task_id=spec["pm_task_id"], actor="owner",
            details={"version": spec["current_version"], "feedback": feedback[:500]},
        )
        self._spawn(self._run_requirements(requirements_id))
        return await self.requirements_detail(requirements_id)

    async def retry_requirements(self, requirements_id: str) -> dict:
        spec = await self._spec_or_404(requirements_id)
        if spec["job_status"] != "failed":
            raise BusinessWorkflowError(409, "There is nothing to retry.")
        try:
            await self.store.claim_job(
                "requirements_specs", requirements_id, job_kind=spec["job_kind"] or "generate",
                job_input=spec.get("job_input") or {}, allow_states=("generating", "ready"),
            )
        except StateConflict as exc:
            raise BusinessWorkflowError(409, str(exc)) from exc
        await self.store.set_plan_requirements_status(spec["plan_id"], "in_progress")
        self._spawn(self._run_requirements(requirements_id))
        return await self.requirements_detail(requirements_id)

    async def _run_requirements(self, requirements_id: str) -> None:
        spec = None
        try:
            spec = await self.store.get_requirements(requirements_id)
            business = await self.store.get_business_plan(spec["business_plan_id"])
            business_version = business["approved_version"]
            approved = await self.store.get_plan_version(business["business_plan_id"], business_version)
            current = (
                await self.store.get_requirements_version(requirements_id, spec["current_version"])
                if spec["current_version"]
                else None
            )
            job_input = spec.get("job_input") or {}
            workspace = Path(business["workspace"])

            if spec["job_kind"] == "revise":
                if current is None:
                    raise HeadlessError("There is no requirements version to revise yet.")
                versions = await self.store.list_requirements_versions(requirements_id)
                history = [v["feedback"] for v in reversed(versions) if v.get("feedback")]
                feedback = job_input.get("feedback") or ""
                prompt = prompts.requirements_revise_prompt(
                    business_plan=approved["plan"], business_version=business_version, document=current["document"],
                    version=current["version"], history=history, feedback=feedback,
                )
            else:
                feedback = None
                prompt = prompts.requirements_generate_prompt(
                    business_plan=approved["plan"], business_version=business_version,
                    previous_document=current["document"] if current else None,
                    previous_version=current["version"] if current else None, reason=job_input.get("reason"),
                )

            turn = await self.runner.run_model(
                prompt, bm.RequirementsTurn, system_prompt=prompts.PRODUCT_MANAGER_SYSTEM, cwd=workspace,
                timeout=self.requirements_timeout,
            )

            if spec["job_kind"] == "revise" and turn.scope_change.material:
                await self.store.set_pending_scope_change(requirements_id, {
                    "feedback": feedback, "explanation": turn.scope_change.explanation, "reply": turn.reply,
                })
                await self.store.finish_job("requirements_specs", requirements_id)
                await self.store.set_plan_requirements_status(spec["plan_id"], "pending_review")
                await self.task_queue.add_event(
                    spec["plan_id"], "requirements_scope_change_proposed", task_id=spec["pm_task_id"],
                    actor="beta-leonis", details={"explanation": turn.scope_change.explanation[:500]},
                )
                return

            if turn.document is None:
                raise HeadlessError("The Product Manager did not return a requirements document. Retry.")

            document = turn.document.model_dump(mode="json")
            validation = bm.validate_requirements(document)
            if validation["errors"]:
                # One repair round with the concrete validation errors.
                repair = await self.runner.run_model(
                    prompt + "\n\n# VALIDATION ERRORS TO FIX\n\n" + "\n".join(f"- {e}" for e in validation["errors"][:30])
                    + "\nReturn the complete corrected document.",
                    bm.RequirementsTurn, system_prompt=prompts.PRODUCT_MANAGER_SYSTEM, cwd=workspace,
                    timeout=self.requirements_timeout,
                )
                if repair.document is not None:
                    repaired = repair.document.model_dump(mode="json")
                    repaired_validation = bm.validate_requirements(repaired)
                    if len(repaired_validation["errors"]) < len(validation["errors"]):
                        turn, document, validation = repair, repaired, repaired_validation

            version = await self.store.add_requirements_version(
                requirements_id, business_plan_version=business_version, document=document,
                stats=bm.requirements_stats(document), validation=validation, change_summary=turn.change_summary,
                changes=bm.diff_requirements(current["document"] if current else None, document),
                feedback=feedback, reply=turn.reply,
            )
            self._write_requirements_draft(spec["plan_id"], business["title"], document, version, business_version)
            await self.store.finish_job("requirements_specs", requirements_id)
            await self.store.set_plan_requirements_status(spec["plan_id"], "pending_review")
            await self._set_pm_execution_status(spec, "awaiting_review")
            await self.task_queue.add_event(
                spec["plan_id"], "requirements_version_ready", task_id=spec["pm_task_id"], actor="beta-leonis",
                details={"version": version, **bm.requirements_stats(document),
                         "validation_errors": len(validation["errors"])},
            )
        except asyncio.CancelledError:
            await self._safe_finish("requirements_specs", requirements_id, "Cancelled because Beta Leonis stopped. Retry.")
            raise
        except Exception as exc:  # noqa: BLE001
            message = str(exc) if isinstance(exc, HeadlessError) else f"Unexpected error: {type(exc).__name__}"
            if not isinstance(exc, HeadlessError):
                logger.exception("Requirements job failed for %s", requirements_id)
            await self._safe_finish("requirements_specs", requirements_id, message)
            if spec is not None:
                try:
                    refreshed = await self.store.get_requirements(requirements_id)
                    if refreshed and refreshed["current_version"]:
                        await self.store.set_plan_requirements_status(spec["plan_id"], "pending_review")
                    await self.task_queue.add_event(
                        spec["plan_id"], "requirements_generation_failed", task_id=spec["pm_task_id"],
                        actor="beta-leonis", details={"error": message[:300]},
                    )
                except Exception:  # noqa: BLE001
                    pass

    def _write_requirements_draft(self, plan_id: str, title: str, document: dict, version: int, business_version: int):
        manager = self.workspace_manager_factory()
        directory = manager.subdirectory(self._workspace(plan_id), ".beta-leonis", "requirements", f"v{version}")
        self._write(directory, "requirements.json", json.dumps(document, indent=2))
        self._write(directory, "SRS.md", bm.render_srs_markdown(
            document, title=title, version=version, business_plan_version=business_version))

    async def _set_pm_execution_status(self, spec: dict, status: str, **fields) -> dict | None:
        executions = await self.task_queue.get_executions(task_id=spec["pm_task_id"], limit=1)
        if executions and executions[0]["status"] in {"running", "awaiting_review"}:
            return await self.task_queue.update_execution(executions[0]["execution_id"], status=status, **fields)
        return executions[0] if executions else None

    async def accept_scope_change(self, requirements_id: str) -> dict:
        """Send a scope-changing request back to business plan refinement."""

        spec = await self._spec_or_404(requirements_id)
        pending = spec.get("pending_scope_change")
        if not pending:
            raise BusinessWorkflowError(409, "There is no pending scope change.")
        try:
            await self.store.reopen_business_plan(spec["business_plan_id"], pending.get("explanation") or "scope change")
        except StateConflict as exc:
            raise BusinessWorkflowError(409, str(exc)) from exc
        await self.store.set_pending_scope_change(requirements_id, None)
        await self.store.set_plan_requirements_status(spec["plan_id"], "in_progress")
        await self.task_queue.add_event(
            spec["plan_id"], "business_plan_reopened", actor="owner",
            details={"reason": (pending.get("explanation") or "")[:500]},
        )
        text = (
            "Requirements feedback that changes the approved business scope:\n"
            f"{pending.get('feedback') or ''}\n\nProduct Manager's assessment: {pending.get('explanation') or ''}\n\n"
            "Please update the business plan accordingly."
        )
        await self.send_message(spec["business_plan_id"], text, kind="feedback")
        return await self.requirements_detail(requirements_id)

    async def dismiss_scope_change(self, requirements_id: str) -> dict:
        await self._spec_or_404(requirements_id)
        await self.store.set_pending_scope_change(requirements_id, None)
        return await self.requirements_detail(requirements_id)

    # ------------------------------------------------------------------
    # Gate 2: requirements approval and hand-off
    # ------------------------------------------------------------------

    async def approve_requirements(self, requirements_id: str, version: int, comment: str | None) -> dict:
        from beta_leonis.integrations.claude_cli import utc_now

        await self._spec_or_404(requirements_id)
        comment = (comment or "").strip()[:2000] or None

        async with self.decision_lock:
            spec = await self.store.get_requirements(requirements_id)
            row = await self.store.get_requirements_version(requirements_id, version)
            if row is None:
                raise BusinessWorkflowError(404, "Requirements version not found.")
            if row["validation"]["errors"]:
                raise BusinessWorkflowError(
                    409, "This version has validation errors. Request changes so the Product Manager fixes them."
                )
            business = await self.store.get_business_plan(spec["business_plan_id"])
            if business["approved_version"] != row["business_plan_version"]:
                raise BusinessWorkflowError(
                    409,
                    f"This version is based on business plan version {row['business_plan_version']}, but version "
                    f"{business['approved_version']} is approved. Wait for the regenerated requirements.",
                )

            workspace = self._workspace(spec["plan_id"])
            manager = self.workspace_manager_factory()
            approved_dir = manager.subdirectory(workspace, ".beta-leonis", "approved")
            artifacts = {
                "directory": ".beta-leonis/approved",
                "files": ["BUSINESS_PLAN.md", "business_plan.json", "SRS.md", "requirements.json"],
                "requirements_version": version,
                "business_plan_version": row["business_plan_version"],
            }
            try:
                result = await self.store.approve_requirements(
                    requirements_id, version=version, comment=comment, artifacts=artifacts,
                    business_plan_version=row["business_plan_version"],
                )
            except StateConflict as exc:
                raise BusinessWorkflowError(409, str(exc)) from exc

            approved_at = result["requirements"]["approved_at"]
            plan_version = await self.store.get_plan_version(business["business_plan_id"], business["approved_version"])
            self._write(approved_dir, "business_plan.json", json.dumps(plan_version["plan"], indent=2))
            self._write(approved_dir, "BUSINESS_PLAN.md", bm.render_business_plan_markdown(
                plan_version["plan"], business["approved_version"], business["approved_at"]))
            self._write(approved_dir, "requirements.json", json.dumps(row["document"], indent=2))
            self._write(approved_dir, "SRS.md", bm.render_srs_markdown(
                row["document"], title=business["title"], version=version,
                business_plan_version=row["business_plan_version"], approved_at=approved_at))

            # From here on the approval covers exactly these files.
            await record_approval(
                self.task_queue, await self.task_queue.get_plan(spec["plan_id"]), Path(workspace), comment
            )

            stats = row["stats"]
            summary = (
                f"Requirements version {version} approved (business plan version {row['business_plan_version']}): "
                f"{stats['functional_requirements']} functional and {stats['non_functional_requirements']} "
                f"non-functional requirements, {stats['user_stories']} user stories, "
                f"{stats['acceptance_criteria']} acceptance criteria. Approved package: .beta-leonis/approved/."
            )
            pm_task = await self.task_queue.get_task(spec["pm_task_id"])
            execution = await self._set_pm_execution_status(spec, "awaiting_review")
            if execution:
                Path(execution["result_file"]).write_text(
                    f"# Result for {spec['pm_task_id']}\n\n{summary}\n\nBETA-LEONIS-STATUS: COMPLETE\n", encoding="utf-8"
                )
            if pm_task and pm_task["status"] == TaskStatus.RUNNING.value:
                await self.task_queue.complete_task(task_id=pm_task["task_id"], result_summary=summary,
                                                    workspace=str(workspace))
            if execution:
                await self.task_queue.update_execution(
                    execution["execution_id"], status="completed", result_summary=summary, finished_at=utc_now()
                )
            await self.store.set_plan_requirements_status(spec["plan_id"], "approved", comment=comment, decided=True)
            await self.task_queue.add_event(
                spec["plan_id"], "requirements_approved", task_id=spec["pm_task_id"], actor="owner",
                details={"version": version, "comment": comment, "approval_id": result["approval_id"],
                         "architect_task_id": spec["architect_task_id"]},
            )

        auto_chain = self.get_auto_chain()
        if auto_chain is not None:
            # The Solution Architect is next; dispatch now instead of waiting for the poll.
            self._spawn(auto_chain.tick())
        return await self.requirements_detail(requirements_id)

    # ------------------------------------------------------------------
    # Views
    # ------------------------------------------------------------------

    async def _business_or_404(self, business_plan_id: str) -> dict:
        business = await self.store.get_business_plan(business_plan_id)
        if business is None:
            raise BusinessWorkflowError(404, "Business plan not found.")
        return business

    async def _spec_or_404(self, requirements_id: str) -> dict:
        spec = await self.store.get_requirements(requirements_id)
        if spec is None:
            raise BusinessWorkflowError(404, "Requirements not found.")
        return spec

    async def stage(self, business: dict, spec: dict | None) -> dict:
        tasks = await self.task_queue.get_tasks(plan_id=business["plan_id"], limit=500) if business.get("plan_id") else []
        running = business["job_status"] == "running"

        if business["status"] == "intake":
            stage = "refinement_in_progress" if running else "business_intake"
        elif business["status"] == "refining":
            stage = "refinement_in_progress" if running else "awaiting_business_plan_approval"
        elif spec is None or spec["job_status"] == "running" or not spec["current_version"]:
            stage = "product_manager_working"
        elif spec["status"] != "approved":
            stage = "awaiting_requirements_approval"
        else:
            open_tasks = [t for t in tasks if t["status"] not in {"completed", "cancelled"}]
            architect = next((t for t in tasks if t["task_id"] == spec.get("architect_task_id")), None)
            if not open_tasks:
                stage = "completed"
            elif architect and architect["status"] in {"queued", "blocked"} and not any(
                t["status"] == "running" for t in tasks
            ):
                stage = "solution_architect_ready"
            else:
                stage = "autonomous_engineering_active"

        current = STAGE_INDEX[stage]
        has_requirements = bool(spec and spec["current_version"])
        steps = []
        for key, label in STAGES:
            index = STAGE_INDEX[key]
            if key == "requirements_ready":
                state = "done" if has_requirements and current >= index else "upcoming"
            elif index < current:
                state = "done"
            elif index == current:
                state = "current"
            else:
                state = "upcoming"
            steps.append({"key": key, "label": label, "state": state})

        failed = (
            business["last_error"] if business["job_status"] == "failed"
            else (spec["last_error"] if spec and spec["job_status"] == "failed" else None)
        )
        return {"stage": stage, "label": dict(STAGES)[stage], "steps": steps, "error": failed}

    def _business_summary(self, business: dict) -> dict:
        return {k: v for k, v in business.items() if k not in {"job_input"}}

    async def list_business_plans(self) -> list[dict]:
        items = []
        for business in await self.store.list_business_plans():
            spec = await self.store.get_requirements_for_business_plan(business["business_plan_id"])
            items.append({
                **self._business_summary(business),
                "requirements_id": spec["requirements_id"] if spec else None,
                "workflow": await self.stage(business, spec),
            })
        return items

    async def business_detail(self, business_plan_id: str) -> dict:
        business = await self._business_or_404(business_plan_id)
        spec = await self.store.get_requirements_for_business_plan(business_plan_id)
        versions = await self.store.list_plan_versions(business_plan_id)
        return {
            "business_plan": self._business_summary(business),
            "messages": await self.store.list_messages(business_plan_id),
            "versions": versions,
            "approvals": await self.store.list_business_approvals(business_plan_id),
            "requirements": (
                {"requirements_id": spec["requirements_id"], "status": spec["status"],
                 "current_version": spec["current_version"], "job_status": spec["job_status"]}
                if spec else None
            ),
            "workflow": await self.stage(business, spec),
        }

    async def list_requirements(self) -> list[dict]:
        items = []
        for spec in await self.store.list_requirements():
            business = await self.store.get_business_plan(spec["business_plan_id"])
            current = (
                await self.store.get_requirements_version(spec["requirements_id"], spec["current_version"])
                if spec["current_version"] else None
            )
            items.append({
                **{k: v for k, v in spec.items() if k != "job_input"},
                "title": business["title"],
                "stats": current["stats"] if current else None,
                "workflow": await self.stage(business, spec),
            })
        return items

    async def requirements_detail(self, requirements_id: str, version: int | None = None) -> dict:
        spec = await self._spec_or_404(requirements_id)
        business = await self.store.get_business_plan(spec["business_plan_id"])
        selected = version or spec["current_version"]
        row = await self.store.get_requirements_version(requirements_id, selected) if selected else None
        if version and row is None:
            raise BusinessWorkflowError(404, "Requirements version not found.")
        approved_plan = (
            await self.store.get_plan_version(business["business_plan_id"], business["approved_version"])
            if business["approved_version"] else None
        )
        return {
            "requirements": {k: v for k, v in spec.items() if k != "job_input"},
            "business_plan": self._business_summary(business),
            "approved_business_plan": approved_plan,
            "version": row,
            "traceability": bm.traceability(row["document"]) if row else None,
            "versions": await self.store.list_requirements_versions(requirements_id),
            "approvals": await self.store.list_requirements_approvals(requirements_id),
            "pm_task": await self.task_queue.get_task(spec["pm_task_id"]),
            "architect_task": (
                await self.task_queue.get_task(spec["architect_task_id"]) if spec["architect_task_id"] else None
            ),
            "workflow": await self.stage(business, spec),
        }
