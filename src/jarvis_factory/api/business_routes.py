"""Business Planning and Requirements Review API.

State-changing requests are protected by the dashboard origin check in
``api/main.py``; every transition is validated by
``BusinessWorkflowService`` and persisted by ``BusinessStore``.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from jarvis_factory.orchestration.business_service import BusinessWorkflowError, BusinessWorkflowService


router = APIRouter(prefix="/api/v1/business", tags=["Beta Leonis Business Planning"])

ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateBusinessPlanRequest(_Request):
    request: str = Field(min_length=10, max_length=8000, description="The business need in plain language.")
    title: str | None = Field(default=None, max_length=120)


class BusinessMessageRequest(_Request):
    message: str | None = Field(default=None, max_length=8000)
    force_plan: bool = False
    edits: list[str] = Field(default_factory=list, max_length=30)


class ChangeRequest(_Request):
    comment: str = Field(min_length=5, max_length=4000)


class ApproveVersionRequest(_Request):
    version: int = Field(ge=1)
    comment: str | None = Field(default=None, max_length=2000)


class RequirementsFeedbackRequest(_Request):
    feedback: str = Field(min_length=3, max_length=4000)


def _service(request: Request) -> BusinessWorkflowService:
    return request.app.state.business_workflow


def _id(value: str) -> str:
    if not ID_PATTERN.fullmatch(value or ""):
        raise HTTPException(status_code=422, detail="Invalid ID.")
    return value


async def _call(coro):
    try:
        return await coro
    except BusinessWorkflowError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


# ----------------------------------------------------------------------
# Business plans
# ----------------------------------------------------------------------


@router.get("/plans")
async def list_business_plans(request: Request):
    return {"items": await _service(request).list_business_plans()}


@router.post("/plans", status_code=status.HTTP_201_CREATED)
async def create_business_plan(request: Request, payload: CreateBusinessPlanRequest):
    return await _call(_service(request).create(payload.request, payload.title))


@router.get("/plans/{business_plan_id}")
async def get_business_plan(request: Request, business_plan_id: str):
    return await _call(_service(request).business_detail(_id(business_plan_id)))


@router.get("/plans/{business_plan_id}/workflow")
async def get_workflow_state(request: Request, business_plan_id: str):
    detail = await _call(_service(request).business_detail(_id(business_plan_id)))
    return {"business_plan_id": business_plan_id, **detail["workflow"],
            "requirements": detail["requirements"], "plan_id": detail["business_plan"]["plan_id"]}


@router.get("/plans/{business_plan_id}/versions/{version}")
async def get_business_plan_version(request: Request, business_plan_id: str, version: int):
    row = await _service(request).store.get_plan_version(_id(business_plan_id), version)
    if row is None:
        raise HTTPException(status_code=404, detail="Version not found.")
    return row


@router.post("/plans/{business_plan_id}/messages", status_code=status.HTTP_202_ACCEPTED)
async def send_business_message(request: Request, business_plan_id: str, payload: BusinessMessageRequest):
    return await _call(_service(request).send_message(
        _id(business_plan_id), payload.message, force_plan=payload.force_plan, edits=payload.edits,
        kind="feedback" if payload.edits else "message",
    ))


@router.post("/plans/{business_plan_id}/request-changes", status_code=status.HTTP_202_ACCEPTED)
async def request_business_changes(request: Request, business_plan_id: str, payload: ChangeRequest):
    return await _call(_service(request).request_business_changes(_id(business_plan_id), payload.comment))


@router.post("/plans/{business_plan_id}/approve")
async def approve_business_plan(request: Request, business_plan_id: str, payload: ApproveVersionRequest):
    return await _call(_service(request).approve_business_plan(_id(business_plan_id), payload.version, payload.comment))


@router.post("/plans/{business_plan_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_business_turn(request: Request, business_plan_id: str):
    return await _call(_service(request).retry_business(_id(business_plan_id)))


# ----------------------------------------------------------------------
# Requirements
# ----------------------------------------------------------------------


@router.get("/requirements")
async def list_requirements(request: Request):
    return {"items": await _service(request).list_requirements()}


@router.get("/requirements/{requirements_id}")
async def get_requirements(request: Request, requirements_id: str, version: int | None = Query(default=None, ge=1)):
    return await _call(_service(request).requirements_detail(_id(requirements_id), version))


@router.post("/requirements/{requirements_id}/feedback", status_code=status.HTTP_202_ACCEPTED)
async def send_requirements_feedback(request: Request, requirements_id: str, payload: RequirementsFeedbackRequest):
    return await _call(_service(request).send_requirements_feedback(_id(requirements_id), payload.feedback))


@router.post("/requirements/{requirements_id}/request-changes", status_code=status.HTTP_202_ACCEPTED)
async def request_requirements_changes(request: Request, requirements_id: str, payload: ChangeRequest):
    return await _call(_service(request).send_requirements_feedback(_id(requirements_id), payload.comment, decision=True))


@router.post("/requirements/{requirements_id}/approve")
async def approve_requirements(request: Request, requirements_id: str, payload: ApproveVersionRequest):
    return await _call(_service(request).approve_requirements(_id(requirements_id), payload.version, payload.comment))


@router.post("/requirements/{requirements_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_requirements(request: Request, requirements_id: str):
    return await _call(_service(request).retry_requirements(_id(requirements_id)))


@router.post("/requirements/{requirements_id}/scope-change/accept", status_code=status.HTTP_202_ACCEPTED)
async def accept_scope_change(request: Request, requirements_id: str):
    return await _call(_service(request).accept_scope_change(_id(requirements_id)))


@router.post("/requirements/{requirements_id}/scope-change/dismiss")
async def dismiss_scope_change(request: Request, requirements_id: str):
    return await _call(_service(request).dismiss_scope_change(_id(requirements_id)))
