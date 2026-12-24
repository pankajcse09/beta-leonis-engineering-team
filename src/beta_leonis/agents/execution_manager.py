import asyncio
import logging

from beta_leonis.agents.execution_service import (
    DeveloperExecutionService,
)


logger = logging.getLogger("beta_leonis.execution.manager")


class ExecutionManager:
    """Controls background Developer Agent executions."""

    def __init__(
        self,
        execution_service: DeveloperExecutionService,
        max_concurrency: int = 1,
    ):
        if max_concurrency < 1:
            raise ValueError("Concurrency must be at least one")

        self.execution_service = execution_service
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.lock = asyncio.Lock()

        self.jobs: dict[str, asyncio.Task] = {}
        self.results: dict[str, dict] = {}
        self.errors: dict[str, str] = {}

    async def submit(self, task_id: str) -> dict:
        """Schedule one eligible Developer task."""

        async with self.lock:

            existing = await self.execution_service.task_queue.get_task(
                task_id
            )

            if existing is None:
                raise LookupError("Task not found")

            if existing["assigned_agent_id"] != "developer":
                raise PermissionError(
                    "Only Developer-assigned tasks can use this endpoint."
                )

            if existing["status"] != "queued":
                raise ValueError(
                    f"Task cannot be executed from status: "
                    f"{existing['status']}"
                )

            current = self.jobs.get(task_id)

            if current is not None and not current.done():
                raise ValueError(
                    "Task execution is already scheduled."
                )

            self.errors.pop(task_id, None)
            self.results.pop(task_id, None)

            job = asyncio.create_task(
                self._run(task_id),
                name=f"beta-leonis-developer-{task_id}",
            )

            self.jobs[task_id] = job

            logger.info(
                "Execution scheduled for task %s",
                task_id,
            )

            return {
                "task_id": task_id,
                "status": "accepted",
                "execution_status": "scheduled",
            }

    async def _run(self, task_id: str):
        """Execute a task under the configured concurrency limit."""

        async with self.semaphore:

            try:
                result = await self.execution_service.execute_task(
                    task_id
                )

                self.results[task_id] = result

                logger.info(
                    "Execution finished for task %s",
                    task_id,
                )

            except Exception as exc:

                self.errors[task_id] = (
                    f"{type(exc).__name__}: {str(exc)[:1000]}"
                )

                logger.exception(
                    "Execution failed for task %s",
                    task_id,
                )

    async def get_status(self, task_id: str) -> dict:
        """Read persistent task status and latest execution result."""

        task = await self.execution_service.task_queue.get_task(
            task_id
        )

        if task is None:
            raise LookupError("Task not found")

        job = self.jobs.get(task_id)

        active = (
            job is not None
            and not job.done()
        )

        events = await self.execution_service.task_queue.get_events(
            task["plan_id"]
        )

        relevant_events = [
            event
            for event in events
            if event["task_id"] == task_id
        ]

        latest_event = (
            relevant_events[-1]
            if relevant_events
            else None
        )

        return {
            "task_id": task_id,
            "plan_id": task["plan_id"],
            "assigned_agent": task["assigned_agent_id"],
            "status": task["status"],
            "active": active,
            "attempt_count": task["attempt_count"],
            "last_error": (
                task["last_error"]
                or self.errors.get(task_id)
            ),
            "latest_event": latest_event,
            "result": self.results.get(task_id),
        }

    async def shutdown(self):
        """Wait for scheduled executions before application shutdown."""

        jobs = [
            job
            for job in self.jobs.values()
            if not job.done()
        ]

        if jobs:
            logger.info(
                "Waiting for %s active executions",
                len(jobs),
            )

            await asyncio.gather(
                *jobs,
                return_exceptions=True,
            )
