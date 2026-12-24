from fastapi import APIRouter, HTTPException, Request

from jarvis_factory.agents.interactive_execution import ExecutionError
from jarvis_factory.api.orchestration_schemas import (
    CancelExecutionRequest,
    FailTaskRequest,
    PrepareExecutionRequest,
    SubmitResultRequest,
)
from jarvis_factory.config.settings import get_settings


router = APIRouter(
    prefix="/api/v1/tasks",
    tags=["Beta Leonis Execution"],
)

queue_router = APIRouter(
    prefix="/api/v1/execution",
    tags=["Beta Leonis Execution"],
)


def _service(request: Request):
    return request.app.state.interactive_execution


def _raise(exc: ExecutionError):
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


# ------------------------------------------------------------
# Legacy SDK-based Developer execution (disabled by default)
# ------------------------------------------------------------

@router.post("/{task_id}/execute", status_code=202)
async def execute_task(
    task_id: str,
    request: Request,
):
    """Legacy non-interactive Developer execution via the Agent SDK.

    Disabled unless LEGACY_SDK_EXECUTION_ENABLED=true. Use the
    interactive Claude Code execution endpoints instead.
    """

    if not get_settings().legacy_sdk_execution_enabled:
        raise HTTPException(
            status_code=403,
            detail=(
                "Non-interactive SDK execution is disabled. Use "
                "POST /api/v1/tasks/{task_id}/execution/prepare and /start "
                "to run the task in a supervised Claude Code session."
            ),
        )

    manager = request.app.state.execution_manager

    try:
        return await manager.submit(task_id)

    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc


@router.get("/{task_id}/execution")
async def get_execution_status(
    task_id: str,
    request: Request,
):
    """Retrieve persistent execution and worker status."""

    manager = request.app.state.execution_manager

    try:
        return await manager.get_status(task_id)

    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


# ------------------------------------------------------------
# Interactive Claude Code execution
# ------------------------------------------------------------

@queue_router.get("/queue")
async def execution_queue(request: Request):
    """Tasks of approved plans with their execution eligibility."""

    return await _service(request).queue()


@router.get("/{task_id}/executions")
async def execution_details(task_id: str, request: Request):
    try:
        return await _service(request).details(task_id)
    except ExecutionError as exc:
        _raise(exc)


@router.post("/{task_id}/execution/prepare", status_code=201)
async def prepare_execution(task_id: str, request: Request, payload: PrepareExecutionRequest):
    try:
        return await _service(request).prepare(task_id, payload.acknowledge_sensitive)
    except ExecutionError as exc:
        _raise(exc)


@router.post("/{task_id}/execution/start", status_code=201)
async def start_execution(task_id: str, request: Request):
    try:
        return await _service(request).start(task_id)
    except ExecutionError as exc:
        _raise(exc)


@router.post("/{task_id}/execution/submit")
async def submit_execution(task_id: str, request: Request, payload: SubmitResultRequest):
    try:
        return await _service(request).submit(task_id, payload.result_summary.strip())
    except ExecutionError as exc:
        _raise(exc)


@router.post("/{task_id}/execution/fail")
async def fail_execution(task_id: str, request: Request, payload: FailTaskRequest):
    try:
        return await _service(request).fail(task_id, payload.reason.strip())
    except ExecutionError as exc:
        _raise(exc)


@router.post("/{task_id}/execution/cancel")
async def cancel_execution(task_id: str, request: Request, payload: CancelExecutionRequest):
    try:
        return await _service(request).cancel(task_id, payload.reason.strip())
    except ExecutionError as exc:
        _raise(exc)


@router.post("/{task_id}/retry")
async def retry_task(task_id: str, request: Request):
    try:
        return await _service(request).retry(task_id)
    except ExecutionError as exc:
        _raise(exc)
