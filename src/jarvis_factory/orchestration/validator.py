from jarvis_factory.agents.registry import AgentRegistry
from jarvis_factory.orchestration.models import TaskPlan


def validate_task_plan(
    plan: TaskPlan,
    registry: AgentRegistry,
) -> None:
    """Validate agent assignments and task dependencies."""

    task_ids = {
        task.task_id for task in plan.tasks
    }

    if len(task_ids) != len(plan.tasks):
        raise ValueError("Duplicate task IDs found")

    # Validate agent assignments and dependencies.
    for task in plan.tasks:

        registry.get_agent(task.assigned_agent_id)

        if task.task_id in task.depends_on:
            raise ValueError(
                f"Task {task.task_id} cannot depend on itself"
            )

        if len(task.depends_on) != len(set(task.depends_on)):
            raise ValueError(
                f"Duplicate dependencies in task {task.task_id}"
            )

        for dependency in task.depends_on:
            if dependency not in task_ids:
                raise ValueError(
                    f"Unknown dependency: {dependency}"
                )

    # Detect dependency cycles.
    dependencies = {
        task.task_id: task.depends_on
        for task in plan.tasks
    }

    visited = set()
    active = set()

    def visit(task_id: str):

        if task_id in active:
            raise ValueError(
                f"Circular dependency detected at {task_id}"
            )

        if task_id in visited:
            return

        active.add(task_id)

        for dependency in dependencies[task_id]:
            visit(dependency)

        active.remove(task_id)
        visited.add(task_id)

    for task_id in dependencies:
        visit(task_id)
