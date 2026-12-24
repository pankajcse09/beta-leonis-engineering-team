from fastapi import APIRouter, HTTPException, Request

from jarvis_factory.agents.monitor import AgentMonitor


router = APIRouter(
    prefix="/api/v1/agents",
    tags=["Beta Leonis Agent Monitoring"],
)


def get_monitor(request: Request) -> AgentMonitor:

    return AgentMonitor(
        task_queue=request.app.state.task_queue,
    )


@router.get("/monitor")
async def agent_monitor(request: Request):
    """Get the complete Beta Leonis agent monitoring dashboard data."""

    monitor = get_monitor(request)

    return await monitor.get_overview()


@router.get("")
async def list_agents(request: Request):
    """List all registered engineering agents."""

    monitor = get_monitor(request)

    agents = await monitor.list_agents()

    return {
        "count": len(agents),
        "items": agents,
    }


@router.get("/{agent_id}")
async def get_agent(
    agent_id: str,
    request: Request,
):
    """Get details and current task information for one agent."""

    monitor = get_monitor(request)

    try:
        return await monitor.get_agent(agent_id)

    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail="Agent not found",
        ) from exc
