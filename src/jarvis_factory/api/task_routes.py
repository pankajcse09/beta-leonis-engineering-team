from fastapi import APIRouter, HTTPException, Query, Request


router = APIRouter(tags=["Beta Leonis Task Management"])


@router.get("/api/v1/tasks")
async def list_tasks(
    request: Request,
    plan_id: str | None = None,
    task_status: str | None = Query(default=None, alias="status"),
    agent_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    """List tasks with optional project, status and agent filters."""

    tasks = await request.app.state.task_queue.get_tasks(
        plan_id=plan_id,
        task_status=task_status,
        agent_id=agent_id,
        limit=limit,
    )

    return {
        "count": len(tasks),
        "items": tasks,
    }


@router.get("/api/v1/tasks/{task_id}")
async def get_task(
    task_id: str,
    request: Request,
):
    """Retrieve an individual task."""

    task = await request.app.state.task_queue.get_task(
        task_id
    )

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found",
        )

    return task


@router.get("/api/v1/orchestration/runs/{run_id}/tasks")
async def get_run_tasks(
    run_id: str,
    request: Request,
):
    """Retrieve all tasks belonging to a project."""

    store = request.app.state.task_queue

    plan = await store.get_plan(run_id)

    if plan is None:
        raise HTTPException(
            status_code=404,
            detail="Task plan not found",
        )

    tasks = await store.get_tasks(
        plan_id=run_id,
    )

    return {
        "run_id": run_id,
        "objective": plan["objective"],
        "count": len(tasks),
        "items": tasks,
    }


@router.get("/api/v1/orchestration/runs/{run_id}/events")
async def get_run_events(
    run_id: str,
    request: Request,
    limit: int = Query(default=200, ge=1, le=500),
):
    """Retrieve the project task audit history."""

    store = request.app.state.task_queue

    plan = await store.get_plan(run_id)

    if plan is None:
        raise HTTPException(
            status_code=404,
            detail="Task plan not found",
        )

    events = await store.get_events(
        plan_id=run_id,
        limit=limit,
    )

    return {
        "run_id": run_id,
        "count": len(events),
        "items": events,
    }


@router.get("/api/v1/events")
async def get_recent_events(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    after_event_id: int | None = Query(default=None, ge=0),
):
    """Retrieve the latest activity across all projects."""

    events = await request.app.state.task_queue.get_recent_events(
        limit=limit,
        after_event_id=after_event_id,
    )

    return {
        "count": len(events),
        "items": events,
    }
