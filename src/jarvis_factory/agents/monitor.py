from jarvis_factory.agents.cli_policies import AGENT_POLICIES
from jarvis_factory.agents.registry import AgentRegistry


TASK_STATUSES = (
    "awaiting_approval",
    "approved",
    "queued",
    "blocked",
    "running",
    "completed",
    "failed",
    "cancelled",
)


class AgentMonitor:
    """Read-only monitoring service for all Beta Leonis agents."""

    def __init__(self, task_queue, registry=None):
        self.task_queue = task_queue
        self.registry = registry or AgentRegistry()

    async def get_agent(self, agent_id: str) -> dict:

        agent = self.registry.get_agent(agent_id)

        tasks = await self.task_queue.get_tasks(
            agent_id=agent_id,
            limit=500,
        )

        counts = {
            status: 0
            for status in TASK_STATUSES
        }

        for task in tasks:
            task_status = task["status"]

            if task_status in counts:
                counts[task_status] += 1

        running_tasks = [
            task for task in tasks
            if task["status"] == "running"
        ]

        if running_tasks:
            status = "busy"
        elif counts["failed"]:
            status = "attention_required"
        elif counts["queued"]:
            status = "queued"
        elif counts["blocked"]:
            status = "blocked"
        else:
            status = "idle"

        # Every agent with a Claude Code policy can be dispatched
        # manually into a supervised, interactive Claude Code session.
        policy = AGENT_POLICIES.get(agent_id)
        manual_available = policy is not None

        activity_dates = [
            task["updated_at"]
            for task in tasks
            if task.get("updated_at")
        ]

        return {
            "agent_id": agent.agent_id,
            "display_name": agent.display_name,
            "role": agent.role,
            "mission": agent.mission,
            "capabilities": list(agent.capabilities),
            "allowed_actions": list(agent.allowed_actions),

            "status": status,

            "execution": {
                "configured_enabled": agent.execution_enabled,
                "manual_execution_available": manual_available,
                "automatic_dispatch_enabled": False,
                "execution_mode": (
                    "manual"
                    if manual_available
                    else "disabled"
                ),
                "runtime": "interactive_claude_code",
                "permission_mode": policy.permission_mode if policy else None,
            },

            "task_counts": counts,
            "total_tasks": len(tasks),

            "current_tasks": running_tasks,

            "recent_tasks": tasks[-10:],

            "last_activity_at": (
                max(activity_dates)
                if activity_dates
                else None
            ),
        }

    async def list_agents(self) -> list[dict]:

        results = []

        for agent in self.registry.list_agents():
            results.append(
                await self.get_agent(agent.agent_id)
            )

        return results

    async def get_overview(self) -> dict:

        agents = await self.list_agents()

        totals = {
            status: sum(
                agent["task_counts"][status]
                for agent in agents
            )
            for status in TASK_STATUSES
        }

        return {
            "service": "Beta Leonis Agent Monitor",
            "status": "healthy",
            "registered_agents": len(agents),
            "busy_agents": sum(
                1 for agent in agents
                if agent["status"] == "busy"
            ),
            "idle_agents": sum(
                1 for agent in agents
                if agent["status"] == "idle"
            ),
            "manual_execution_agents": sum(
                1 for agent in agents
                if agent["execution"]["manual_execution_available"]
            ),
            "automatic_execution_enabled": False,
            "total_tasks": sum(totals.values()),
            "task_counts": totals,
            "agents": agents,
        }
