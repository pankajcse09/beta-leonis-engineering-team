"""Gated automatic workflow for newly imported plans.

``gated_auto`` plans follow this flow:

1. Plan approval (LangGraph approval gate, unchanged).
2. Product Manager tasks run manually, exactly like the manual flow.
3. Requirements approval: once every Product Manager task is completed,
   a human approves the requirements (or requests changes). Every other
   task is held until then.
4. Automatic chain: Solution Architect, Developer, Code Reviewer and QA
   Engineer tasks are dispatched one at a time by Beta Leonis and completed
   when Claude Code finishes with ``BETA-LEONIS-STATUS: COMPLETE`` in
   RESULT.md. Claude Code's own permission prompts are still answered by
   the human in the terminal. Anything unexpected pauses the chain, and
   so does a Code Reviewer result whose ``BETA-LEONIS-RISK`` line says
   HIGH or CRITICAL, or is missing.
   The requirements approval covers one exact version of the documents
   (``requirements_approval``). When they change, or an agent asks for a
   change, every engineering task is held until the human decides.
5. DevOps Engineer tasks stay manual (acknowledgement, start, submit).

``business_gated`` plans come from the Business Planning workflow: the
user refines and approves a business plan (which creates and approves the
Beta Leonis plan), the Product Manager generates the requirements specification
headlessly, and the user approves the requirements in the Requirements
Review Center. From there the same automatic chain as ``gated_auto``
runs; DevOps stays manual.

Plans without a workflow mode (created before this feature) keep the
fully manual flow.
"""

from __future__ import annotations

import re

WORKFLOW_MANUAL = "manual"
WORKFLOW_GATED_AUTO = "gated_auto"
WORKFLOW_BUSINESS = "business_gated"
# Modes selectable for Plan Builder imports (business_gated is set only by
# the Business Planning workflow).
WORKFLOW_MODES = {WORKFLOW_MANUAL, WORKFLOW_GATED_AUTO}
GATED_MODES = {WORKFLOW_GATED_AUTO, WORKFLOW_BUSINESS}

REQUIREMENTS_AGENT = "product_manager"
AUTO_AGENTS = ("solution_architect", "developer", "code_reviewer", "qa_engineer")
MANUAL_AGENTS = (REQUIREMENTS_AGENT, "devops_engineer")

# Requirements states (computed)
REQ_NOT_APPLICABLE = "not_applicable"  # manual workflow
REQ_NOT_REQUIRED = "not_required"      # plan has no Product Manager task
REQ_IN_PROGRESS = "in_progress"        # Product Manager tasks not all completed
REQ_PENDING_REVIEW = "pending_review"  # waiting for the human decision
REQ_APPROVED = "approved"
REQ_CHANGE = "change_proposed"         # approval no longer matches the requirements

# JARVIS-STATUS is the marker used before the project was renamed. It is
# still accepted so results written by earlier task instructions count.
STATUS_MARKER = re.compile(
    r"^\s*(?:BETA-LEONIS|JARVIS)-STATUS:\s*(COMPLETE|BLOCKED|FAILED)\b[:\s-]*(.*)$",
    re.IGNORECASE | re.MULTILINE,
)

# Agents that must rate the work they looked at before the chain continues.
RISK_AGENTS = ("code_reviewer",)
RISK_LEVELS = ("NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL")
STOP_RISKS = {"HIGH", "CRITICAL"}

RISK_MARKER = re.compile(
    r"^[ \t]*BETA-LEONIS-RISK:[ \t]*(NONE|LOW|MEDIUM|HIGH|CRITICAL)\b(.*)$",
    re.IGNORECASE | re.MULTILINE,
)


def is_gated(plan: dict | None) -> bool:
    return bool(plan) and plan.get("workflow_mode") in GATED_MODES


def is_business(plan: dict | None) -> bool:
    return bool(plan) and plan.get("workflow_mode") == WORKFLOW_BUSINESS


def is_managed_requirements_task(plan: dict | None, task: dict) -> bool:
    """The Product Manager task of a business plan is driven by the
    Requirements Review Center, not by the Execution Queue."""

    return is_business(plan) and task["assigned_agent_id"] == REQUIREMENTS_AGENT


def requirements_state(plan: dict | None, pm_status_counts: dict[str, int]) -> str:
    """Return the requirements gate state of a plan.

    ``pm_status_counts`` maps task status -> count for the plan's
    Product Manager tasks.
    """

    if not is_gated(plan):
        return REQ_NOT_APPLICABLE

    if plan.get("requirements_status") == REQ_CHANGE:
        return REQ_CHANGE

    if is_business(plan):
        # Driven by the Requirements Review Center (plans.requirements_status).
        status = plan.get("requirements_status")
        if status == REQ_APPROVED:
            return REQ_APPROVED
        if status == REQ_PENDING_REVIEW:
            return REQ_PENDING_REVIEW
        return REQ_IN_PROGRESS

    relevant = {k: v for k, v in pm_status_counts.items() if k != "cancelled" and v}

    if not relevant:
        return REQ_NOT_REQUIRED

    if set(relevant) != {"completed"}:
        return REQ_IN_PROGRESS

    if plan.get("requirements_status") == REQ_APPROVED:
        return REQ_APPROVED

    return REQ_PENDING_REVIEW


def pm_counts_from_tasks(tasks) -> dict[str, int]:
    counts: dict[str, int] = {}
    for task in tasks:
        if task["assigned_agent_id"] == REQUIREMENTS_AGENT:
            counts[task["status"]] = counts.get(task["status"], 0) + 1
    return counts


def gate_reason(plan: dict | None, task: dict, req_state: str) -> str | None:
    """Why the requirements gate holds this task (None when it does not)."""

    if not is_gated(plan) or task["assigned_agent_id"] == REQUIREMENTS_AGENT:
        return None

    if req_state in {REQ_APPROVED, REQ_NOT_REQUIRED}:
        return None

    if req_state == REQ_CHANGE:
        return "The approved requirements changed. Approve or reject the change on the Orchestrator page."

    if is_business(plan):
        if req_state == REQ_PENDING_REVIEW:
            return "Waiting for requirements approval in the Requirements Review Center."
        return "Waiting for the Product Manager's requirements and your approval in the Requirements Review Center."

    if req_state == REQ_PENDING_REVIEW:
        return "Waiting for requirements approval in the Approval Center."

    return "Waiting for the Product Manager tasks to finish and be approved."


def is_auto_task(plan: dict | None, task: dict) -> bool:
    return is_gated(plan) and task["assigned_agent_id"] in AUTO_AGENTS


def parse_result_status(text: str | None) -> tuple[str | None, str]:
    """Return (status, note) from the last BETA-LEONIS-STATUS line, if any."""

    if not text:
        return None, ""

    matches = list(STATUS_MARKER.finditer(text))

    if not matches:
        return None, ""

    last = matches[-1]
    return last.group(1).upper(), last.group(2).strip()[:500]


def parse_result_risk(text: str | None) -> tuple[str | None, str]:
    """Return (risk, note) from the highest BETA-LEONIS-RISK line, if any.

    The highest line wins, not the last, so a serious finding cannot be
    hidden by a milder line further down.
    """

    matches = list(RISK_MARKER.finditer(text or ""))

    if not matches:
        return None, ""

    worst = max(matches, key=lambda match: RISK_LEVELS.index(match.group(1).upper()))
    return worst.group(1).upper(), worst.group(2).strip(" \t:-")[:500]


def risk_stop_reason(task: dict, text: str | None) -> str | None:
    """Why a COMPLETE result must still wait for the human (None if it need not)."""

    if task["assigned_agent_id"] not in RISK_AGENTS:
        return None

    risk, note = parse_result_risk(text)

    if risk is None:
        return (
            f"{task['task_id']} finished without a valid 'BETA-LEONIS-RISK' line in RESULT.md. "
            "Read the review before continuing."
        )

    if risk in STOP_RISKS:
        return f"{task['task_id']} reported {risk} risk" + (f": {note}" if note else ".")

    return None


def chain_summary(plan: dict, tasks: list[dict], req_state: str | None) -> dict:
    """Human-readable state of a gated plan's automatic chain."""

    def open_(task):
        return task["status"] not in {"completed", "cancelled"}

    auto_open = [t for t in tasks if t["assigned_agent_id"] in AUTO_AGENTS and open_(t)]
    devops_open = [t for t in tasks if t["assigned_agent_id"] == "devops_engineer" and open_(t)]
    auto_total = [t for t in tasks if t["assigned_agent_id"] in AUTO_AGENTS and t["status"] != "cancelled"]
    running = [t for t in tasks if t["status"] == "running"]

    if req_state == REQ_CHANGE:
        state = "requirements_change"
    elif req_state not in {REQ_APPROVED, REQ_NOT_REQUIRED}:
        state = "awaiting_requirements_approval" if req_state == REQ_PENDING_REVIEW else "requirements_in_progress"
    elif plan.get("auto_paused_reason"):
        state = "paused"
    elif auto_open:
        state = "running"
    elif devops_open:
        state = "manual_devops"
    else:
        state = "finished"

    return {
        "chain_state": state,
        "auto_completed": len(auto_total) - len(auto_open),
        "auto_total": len(auto_total),
        "devops_open": len(devops_open),
        "running_task_id": running[0]["task_id"] if running else None,
    }
