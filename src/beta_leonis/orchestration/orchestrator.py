"""The Orchestrator: one coordinator for all six agents, with a human in the loop.

It is ordinary code, not another model. For every gated plan it works out
the single next step and who owns it:

* an **agent** step runs by itself (Architect, Developer, Code Reviewer, QA
  through ``AutoChainRunner``), and
* a **human** step waits: plan and requirements approval, starting the Product
  Manager and DevOps, and every result that ``routing.route`` would not
  advance or send back by itself.

Agents never talk to each other. Each one reports in its own ``RESULT.md``;
the Orchestrator reads it, runs the security gate, and passes each
observation to the agent responsible for its root cause.

``decide`` is the only way to act on a human step from here. It accepts only
the actions the current step offers, so a stale page cannot skip a gate.
"""

from __future__ import annotations

import asyncio

from datetime import datetime, timedelta, timezone

from beta_leonis.agents.interactive_execution import (
    MAX_REWORK_ROUNDS,
    ExecutionError,
    InteractiveExecutionService,
)
from beta_leonis.integrations.claude_cli import TerminalSessionManager
from beta_leonis.memory.task_queue import TaskQueueStore
from beta_leonis.orchestration import routing
from beta_leonis.orchestration import workflow_policy as wf
from beta_leonis.orchestration.guardrails import RULES, GuardrailError
from beta_leonis.orchestration.models import TaskStatus
from beta_leonis.orchestration.requirements_approval import (
    add_approved_request,
    describe_changes,
    read_requirements,
    restore_requirements,
)

# A finished result is not offered to the human while the gate and the router
# are still busy with it. After this time something went wrong: ask the human.
SETTLE_TIME = timedelta(seconds=30)

HUMAN, AGENT, DONE = "human", "agent", "done"
# Agents whose work can be redone when a later agent finds a problem.
REWORK_AGENTS = {"solution_architect", "developer"}


def rework_targets(held: dict, tasks: list[dict]) -> list[dict]:
    """Tasks a held result can be sent back to, nearest first, then the task itself."""

    found = [
        task
        for task in routing.ancestors(held, tasks)
        if task["assigned_agent_id"] in REWORK_AGENTS and task["status"] == TaskStatus.COMPLETED.value
    ]
    return [{"task_id": task["task_id"], "title": task["title"]} for task in [*found, held]]


def next_step(plan: dict, tasks: list[dict], live_task_ids: set[str]) -> dict:
    """The one thing that has to happen next, and whether a human or an agent does it."""

    def step(owner, kind, message, task=None, actions=(), **extra):
        return {
            "owner": owner,
            "kind": kind,
            "message": message,
            "task_id": task["task_id"] if task else None,
            "title": task["title"] if task else None,
            "agent_id": task["assigned_agent_id"] if task else None,
            "actions": list(actions),
            **extra,
        }

    if plan["status"] != TaskStatus.APPROVED.value:
        return step(HUMAN, "approve_plan", "Approve or reject the plan.")

    for task in tasks:
        if task["status"] == TaskStatus.RUNNING.value and task["task_id"] in live_task_ids:
            return step(AGENT, "working", "Working. Answer its permission prompts in the Execution Queue.", task)

    if plan.get("requirements_status") == wf.REQ_CHANGE:
        return step(
            HUMAN,
            "requirements_change",
            "The approved requirements would change, so your approval no longer counts. All engineering work waits.",
            None,
            ("approve_change", "reject_change"),
        )

    paused = plan.get("auto_paused_reason")

    for task in tasks:
        if task["status"] in {TaskStatus.RUNNING.value, TaskStatus.FAILED.value}:
            if wf.is_managed_requirements_task(plan, task):
                continue
            failed = task["status"] == TaskStatus.FAILED.value
            about_task = paused if paused and task["task_id"] in paused else None
            return step(
                HUMAN,
                "review_result",
                about_task or (task["last_error"] if failed else None) or "Finished. Review the result.",
                task,
                ("send_back",) if failed else ("accept", "send_back"),
                send_back_targets=(
                    [{"task_id": task["task_id"], "title": task["title"]}]
                    if task["assigned_agent_id"] == wf.REQUIREMENTS_AGENT
                    else rework_targets(task, tasks)
                ),
            )

    req_state = wf.requirements_state(plan, wf.pm_counts_from_tasks(tasks))

    if req_state == wf.REQ_PENDING_REVIEW:
        return step(HUMAN, "approve_requirements", "Approve the requirements or request changes.")

    if wf.is_business(plan) and req_state == wf.REQ_IN_PROGRESS:
        return step(HUMAN, "requirements_review", "Follow the requirements in the Requirements Review Center.")

    queued = [task for task in tasks if task["status"] == TaskStatus.QUEUED.value]

    for task in queued:
        if task["assigned_agent_id"] == wf.REQUIREMENTS_AGENT:
            return step(HUMAN, "start_agent", "Ready. Start the Product Manager.", task, ("start",))

    if paused:
        return step(HUMAN, "paused", paused, None, ("resume",))

    auto = sorted(
        (task for task in queued if wf.is_auto_task(plan, task)),
        key=lambda task: (wf.AUTO_AGENTS.index(task["assigned_agent_id"]), task["created_at"]),
    )
    if auto:
        return step(AGENT, "starting", "Ready. The Orchestrator starts it as soon as a session is free.", auto[0])

    for task in queued:
        return step(
            HUMAN, "start_agent", "Ready. Check the review and QA results, then start DevOps.", task, ("start",)
        )

    if all(task["status"] in {TaskStatus.COMPLETED.value, TaskStatus.CANCELLED.value} for task in tasks):
        return step(DONE, "finished", "All tasks are finished.")

    return step(HUMAN, "stuck", "No task can start. A task it depends on was cancelled or is missing.")


class Orchestrator:
    def __init__(
        self,
        task_queue: TaskQueueStore,
        execution: InteractiveExecutionService,
        auto_chain,
        terminals: TerminalSessionManager,
    ):
        self.task_queue = task_queue
        self.execution = execution
        self.auto_chain = auto_chain
        self.terminals = terminals
        self._lock = asyncio.Lock()
        self._ticks: set[asyncio.Task] = set()

    def _live_task_ids(self) -> set[str]:
        return {
            session["ref_id"]
            for session in self.terminals.list()
            if session["kind"] == "execution" and session["active"]
        }

    async def _describe(self, plan: dict) -> dict:
        tasks = await self.task_queue.get_tasks(plan_id=plan["plan_id"], limit=500)
        step = next_step(plan, tasks, self._live_task_ids())
        step.update(findings=[], observations=[], risk=None, risk_note="", needs_acknowledgement=False, change=None)

        if step["kind"] == "requirements_change":
            approved = await self.task_queue.approved_requirements(plan["plan_id"])
            change = await self.task_queue.proposed_requirements(plan["plan_id"])
            proposer = next((task for task in tasks if task["task_id"] == change["task_id"]), None)
            if proposer:
                step.update(
                    task_id=proposer["task_id"], title=proposer["title"], agent_id=proposer["assigned_agent_id"]
                )
            step["change"] = {
                "version": change["version"],
                "approved_version": approved["version"],
                "request": change["request"],
                "files": describe_changes(approved["files"], change["files"]),
            }

        if step["kind"] == "review_result":
            task = next(item for item in tasks if item["task_id"] == step["task_id"])
            executions = await self.task_queue.get_executions(task_id=task["task_id"], limit=1)
            if executions:
                content = self.execution._read_result(executions[0])
                findings = await self.execution.guardrail_findings(executions[0])
                if executions[0]["mode"] == "auto":
                    settled = task["task_id"] in (plan.get("auto_paused_reason") or "")
                else:
                    settled = findings is not None
                age = datetime.now(timezone.utc) - datetime.fromisoformat(executions[0]["updated_at"])
                if task["status"] == TaskStatus.RUNNING.value and not settled and age < SETTLE_TIME:
                    step.update(
                        owner=AGENT, kind="checking", message="The security gate is checking the result.", actions=[]
                    )
                if findings is None:
                    message = "The security gate has not checked this result."
                    findings = [{"rule": "check_failed", "message": message, "keys": []}]
                step["findings"] = [] if step["kind"] == "checking" else findings
                if task["assigned_agent_id"] in routing.REPORTING_AGENTS:
                    observations = routing.parse_observations(content)[0]
                    step["observations"] = [item.public() for item in observations]
                if task["assigned_agent_id"] in wf.RISK_AGENTS:
                    step["risk"], step["risk_note"] = wf.parse_result_risk(content)
                step["needs_acknowledgement"] = (
                    wf.parse_result_status(content)[0] != "COMPLETE"
                    or bool(step["findings"])
                    or routing.route(task, tasks, content, []).action != routing.ADVANCE
                )

        return {
            "plan_id": plan["plan_id"],
            "project_name": plan.get("project_name"),
            "objective": plan["objective"],
            "step": step,
            "tasks": [
                {key: task[key] for key in ("task_id", "title", "assigned_agent_id", "status", "attempt_count")}
                for task in tasks
            ],
            "can_pause": plan["status"] == TaskStatus.APPROVED.value
            and not plan.get("auto_paused_reason")
            and step["owner"] == AGENT,
        }

    async def overview(self) -> dict:
        plans = [
            plan
            for plan in await self.task_queue.list_plans(limit=500)
            if wf.is_gated(plan)
            and plan["status"] in {TaskStatus.APPROVED.value, TaskStatus.AWAITING_APPROVAL.value}
        ]
        items = [await self._describe(plan) for plan in plans]
        # What needs the human comes first; finished plans come last.
        items.sort(key=lambda item: (HUMAN, AGENT, DONE).index(item["step"]["owner"]))
        return {
            "waiting_for_you": sum(item["step"]["owner"] == HUMAN for item in items),
            "items": items,
            "guardrails": list(RULES),
            "max_rework_rounds": MAX_REWORK_ROUNDS,
        }

    async def decide(
        self,
        plan_id: str,
        action: str,
        task_id: str | None = None,
        comment: str | None = None,
        target_task_id: str | None = None,
        acknowledge: bool = False,
        version: int | None = None,
    ) -> dict:
        comment = (comment or "").strip()

        async with self._lock:
            plan = await self.task_queue.get_plan(plan_id)
            if plan is None:
                raise ExecutionError(404, "Plan not found.")
            if not wf.is_gated(plan):
                raise ExecutionError(409, "This plan uses the manual workflow; the Orchestrator does not manage it.")

            current = await self._describe(plan)
            step = current["step"]

            if action == "pause":
                if not current["can_pause"]:
                    raise ExecutionError(409, "There is no automatic work to pause.")
                await self.task_queue.set_auto_pause(plan_id, comment or "Paused by you.", actor="owner")
                return await self._refreshed(plan_id)

            if action not in step["actions"] or task_id != step["task_id"]:
                raise ExecutionError(409, f"That decision is no longer open. Current step: {step['message']}")

            if action == "start":
                await self.execution.prepare(task_id, acknowledge_sensitive=True)
                await self.execution.start(task_id)

            elif action == "accept":
                if step["needs_acknowledgement"] and not acknowledge:
                    raise ExecutionError(428, "This result was stopped for a reason. Confirm that you accept the risk.")
                keys = [key for finding in step["findings"] for key in finding["keys"]]
                await self.execution.submit(
                    task_id,
                    "Accepted by the operator"
                    + (" with known risk" if step["needs_acknowledgement"] else "")
                    + (f": {comment}" if comment else "."),
                )
                if keys:
                    await self.task_queue.add_event(
                        plan_id,
                        "guardrails_accepted",
                        task_id=task_id,
                        actor="owner",
                        details={"keys": keys, "comment": comment},
                    )
                # A pause the human asked for stays; a pause about this task is settled.
                if task_id in (plan.get("auto_paused_reason") or ""):
                    await self.task_queue.set_auto_pause(plan_id, None, actor="owner")

            elif action == "send_back":
                if len(comment) < 5:
                    raise ExecutionError(422, "Say what has to change (at least 5 characters).")
                allowed = [target["task_id"] for target in step["send_back_targets"]]
                target = target_task_id or allowed[0]
                if target not in allowed:
                    raise ExecutionError(422, "The work cannot be sent back to that task.")
                executions = await self.task_queue.get_executions(task_id=task_id, limit=1)
                # The report is relayed here, so agents need not read each other's.
                relayed = [
                    f"[{item['kind']} {item['level']}] {item['text']}" for item in step["observations"]
                ] + [f"[GUARDRAIL] {item['message']}" for item in step["findings"]]
                await self.execution.send_back(
                    task_id,
                    target,
                    "\n".join([" ".join(comment.split()), *relayed]),
                    MAX_REWORK_ROUNDS,
                    refused_execution_id=(
                        executions[0]["execution_id"] if executions and step["findings"] else None
                    ),
                )

            elif action in {"approve_change", "reject_change"}:
                await self._decide_change(plan, step, action == "approve_change", version, comment)

            elif action == "resume":
                await self.task_queue.set_auto_pause(plan_id, None, actor="owner")

            tick = asyncio.create_task(self.auto_chain.tick())
            self._ticks.add(tick)
            tick.add_done_callback(self._ticks.discard)
            return await self._refreshed(plan_id)

    async def _decide_change(self, plan: dict, step: dict, approve: bool, version: int | None, comment: str) -> None:
        """Bind a new approval to the version the human saw, or restore the approved one."""

        plan_id = plan["plan_id"]
        if version != step["change"]["version"]:
            raise ExecutionError(409, "The change was updated. Look at the latest version first.")
        if not approve and len(comment) < 5:
            raise ExecutionError(422, "Say why, so the agent can continue (at least 5 characters).")

        tasks = await self.task_queue.get_tasks(plan_id=plan_id, limit=500)
        workspace = self.execution._project_workspace(plan_id)
        change = await self.task_queue.proposed_requirements(plan_id)

        try:
            if approve:
                current = await asyncio.to_thread(read_requirements, workspace, plan, tasks)
                if current != change["files"]:
                    await self.task_queue.propose_requirements_change(plan_id, current, change["request"], None)
                    raise ExecutionError(409, "The requirements changed again. Look at the latest version first.")
                if change["request"]:
                    await asyncio.to_thread(add_approved_request, workspace, version, change["request"])
                    current = await asyncio.to_thread(read_requirements, workspace, plan, tasks)
                await self.task_queue.decide_requirements_change(plan_id, version, True, current, comment or None)
                return

            approved = await self.task_queue.approved_requirements(plan_id)
            await asyncio.to_thread(restore_requirements, workspace, plan, tasks, approved["files"])
            await self.task_queue.decide_requirements_change(plan_id, version, False, None, comment)
        except GuardrailError as exc:
            raise ExecutionError(409, str(exc)) from exc
        except ValueError as exc:
            raise ExecutionError(409, str(exc)) from exc

        proposer = next((task for task in tasks if task["task_id"] == change["task_id"]), None)
        if proposer is None or proposer["status"] not in {TaskStatus.RUNNING.value, TaskStatus.FAILED.value}:
            await self.task_queue.set_auto_pause(plan_id, None, actor="owner")
            return
        try:
            await self.execution.send_back(
                proposer["task_id"],
                proposer["task_id"],
                "The change to the approved requirements was rejected and the approved documents were restored. "
                f"Continue with the approved version. {' '.join(comment.split())}",
                MAX_REWORK_ROUNDS,
            )
        except ExecutionError:
            # Sent back too often: the result stays with the human as an ordinary review.
            await self.task_queue.set_auto_pause(
                plan_id, f"{proposer['task_id']} needs you: it was already sent back {MAX_REWORK_ROUNDS} times."
            )

    async def _refreshed(self, plan_id: str) -> dict:
        return await self._describe(await self.task_queue.get_plan(plan_id))
