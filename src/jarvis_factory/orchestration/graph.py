from typing import Any, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt

from jarvis_factory.agents.registry import AgentRegistry
from jarvis_factory.orchestration.models import (
    PlannedTask,
    RiskLevel,
    TaskPlan,
    TaskStatus,
)
from jarvis_factory.orchestration.validator import validate_task_plan


class OrchestrationState(TypedDict, total=False):
    run_id: str
    objective: str
    plan: dict[str, Any]
    status: str
    approval: dict[str, Any]
    execution_status: str


async def create_task_plan(state: OrchestrationState) -> dict:
    run_id = state["run_id"]
    objective = state["objective"]

    if state.get("plan"):
        plan = TaskPlan.model_validate(state["plan"])

        if plan.objective != objective:
            raise ValueError("Plan objective mismatch")

        plan.plan_id = run_id

    else:
        tasks = [
            PlannedTask(
                task_id=f"{run_id}-requirements",
                title="Analyze requirements",
                description=f"Analyze requirements for: {objective}",
                assigned_agent_id="product_manager",
                risk_level=RiskLevel.LOW,
            ),
            PlannedTask(
                task_id=f"{run_id}-architecture",
                title="Design architecture",
                description="Design application architecture and database.",
                assigned_agent_id="solution_architect",
                depends_on=[f"{run_id}-requirements"],
            ),
            PlannedTask(
                task_id=f"{run_id}-implementation",
                title="Implement application",
                description="Implement approved software requirements.",
                assigned_agent_id="developer",
                depends_on=[f"{run_id}-architecture"],
            ),
            PlannedTask(
                task_id=f"{run_id}-review",
                title="Review application code",
                description="Review code quality and security.",
                assigned_agent_id="code_reviewer",
                depends_on=[f"{run_id}-implementation"],
                risk_level=RiskLevel.HIGH,
            ),
            PlannedTask(
                task_id=f"{run_id}-testing",
                title="Test application",
                description="Execute application tests.",
                assigned_agent_id="qa_engineer",
                depends_on=[f"{run_id}-implementation"],
            ),
            PlannedTask(
                task_id=f"{run_id}-deployment",
                title="Prepare deployment",
                description="Prepare build and deployment configuration.",
                assigned_agent_id="devops_engineer",
                depends_on=[
                    f"{run_id}-review",
                    f"{run_id}-testing",
                ],
                risk_level=RiskLevel.HIGH,
            ),
        ]

        plan = TaskPlan(
            plan_id=run_id,
            objective=objective,
            tasks=tasks,
            status=TaskStatus.AWAITING_APPROVAL,
        )

    plan.status = TaskStatus.AWAITING_APPROVAL

    for task in plan.tasks:
        task.status = TaskStatus.AWAITING_APPROVAL
        task.requires_approval = True

    validate_task_plan(plan, AgentRegistry())

    return {
        "plan": plan.model_dump(mode="json"),
        "status": TaskStatus.AWAITING_APPROVAL.value,
        "execution_status": "not_started",
    }


def approval_gate(state: OrchestrationState) -> dict:
    plan = TaskPlan.model_validate(state["plan"])

    decision = interrupt({
        "event": "approval_required",
        "run_id": state["run_id"],
        "objective": plan.objective,
        "message": "Review and approve the software task plan.",
        "tasks": [
            {
                "task_id": task.task_id,
                "title": task.title,
                "assigned_agent": task.assigned_agent_id,
                "dependencies": task.depends_on,
                "risk": task.risk_level.value,
            }
            for task in plan.tasks
        ],
    })

    approved = (
        isinstance(decision, dict)
        and decision.get("approved") is True
    )

    if approved:
        plan.status = TaskStatus.APPROVED

        for task in plan.tasks:
            task.status = TaskStatus.APPROVED

        result_status = TaskStatus.APPROVED.value

    else:
        plan.status = TaskStatus.REJECTED

        for task in plan.tasks:
            task.status = TaskStatus.CANCELLED

        result_status = TaskStatus.REJECTED.value

    return {
        "plan": plan.model_dump(mode="json"),
        "approval": decision,
        "status": result_status,
        "execution_status": "not_started",
    }


def build_orchestrator(checkpointer: Any):
    builder = StateGraph(OrchestrationState)

    builder.add_node("create_plan", create_task_plan)
    builder.add_node("approval_gate", approval_gate)

    builder.add_edge(START, "create_plan")
    builder.add_edge("create_plan", "approval_gate")
    builder.add_edge("approval_gate", END)

    return builder.compile(checkpointer=checkpointer)
