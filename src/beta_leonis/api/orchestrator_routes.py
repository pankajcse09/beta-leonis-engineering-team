from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from beta_leonis.agents.interactive_execution import ExecutionError

router = APIRouter(prefix="/api/v1/orchestrator", tags=["Beta Leonis Orchestrator"])


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["start", "accept", "send_back", "pause", "resume", "approve_change", "reject_change"]
    task_id: str | None = Field(default=None, max_length=100)
    comment: str | None = Field(default=None, max_length=2000)
    target_task_id: str | None = Field(default=None, max_length=100)
    # Explicit confirmation when a guardrail or a risky review stopped the result.
    acknowledge: bool = False
    # The requirements version on screen, so an approval never covers a later one.
    version: int | None = None


@router.get("")
async def overview(request: Request):
    return await request.app.state.team_orchestrator.overview()


@router.post("/plans/{plan_id}/decisions")
async def decide(plan_id: str, request: Request, payload: DecisionRequest):
    try:
        # Shares the lock with plan deletion and the approval endpoints.
        async with request.app.state.decision_lock:
            return await request.app.state.team_orchestrator.decide(plan_id, **payload.model_dump())
    except ExecutionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
