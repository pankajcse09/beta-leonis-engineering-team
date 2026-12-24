import logging

from jarvis_factory.agents.developer_agent import (
    DeveloperAgent,
)

from jarvis_factory.memory.task_queue import (
    TaskQueueStore,
)

from jarvis_factory.orchestration.models import (
    PlannedTask,
    RiskLevel,
    TaskStatus,
)


logger = logging.getLogger("jarvis.execution")


class DeveloperExecutionService:
    """Controlled execution service for the Developer agent."""

    def __init__(
        self,
        task_queue: TaskQueueStore,
        agent=None,
    ):
        self.task_queue = task_queue
        self.agent = agent or DeveloperAgent()

    async def execute_task(self, task_id: str) -> dict:

        # 1. Inspect the assigned task.
        existing = await self.task_queue.get_task(task_id)

        if existing is None:
            raise LookupError("Task not found")

        if existing["assigned_agent_id"] != "developer":
            raise PermissionError(
                "This task is not assigned to the Developer agent."
            )

        # 2. Atomically claim the task.
        claimed = await self.task_queue.claim_task(
            task_id=task_id,
            agent_id="developer",
        )

        logger.info(
            "Developer claimed task: %s",
            task_id,
        )

        # 3. Build the authorized execution object.
        task = PlannedTask(
            task_id=claimed["task_id"],
            title=claimed["title"],
            description=claimed["description"],
            assigned_agent_id=claimed["assigned_agent_id"],
            depends_on=claimed["depends_on"],
            risk_level=RiskLevel(claimed["risk_level"]),
            status=TaskStatus.RUNNING,
            requires_approval=claimed["requires_approval"],
        )

        try:

            # 4. Execute inside the assigned workspace.
            result = await self.agent.execute_task(task)

            if not result.success:
                raise RuntimeError(
                    "Developer agent reported unsuccessful execution."
                )

            # 5. Persist successful completion.
            updated_tasks = await self.task_queue.complete_task(
                task_id=task_id,
                result_summary=result.response,
                workspace=result.workspace,
            )

            completed = await self.task_queue.get_task(task_id)

            logger.info(
                "Developer completed task: %s",
                task_id,
            )

            return {
                "success": True,
                "task_id": task_id,
                "status": completed["status"],
                "workspace": result.workspace,
                "report": result.response,
                "unlocked_tasks": [
                    item["task_id"]
                    for item in updated_tasks
                    if item["status"] == TaskStatus.QUEUED.value
                    and item["task_id"] != task_id
                ],
            }

        except Exception as exc:

            logger.exception(
                "Developer task execution failed: %s",
                task_id,
            )

            # Record execution failure for inspection.
            await self.task_queue.fail_task(
                task_id=task_id,
                error=f"{type(exc).__name__}: {exc}",
            )

            raise
