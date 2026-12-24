from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4

from pydantic import BaseModel, Field


class TaskStatus(str, Enum):
    DRAFT = "draft"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    QUEUED = "queued"
    RUNNING = "running"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PlannedTask(BaseModel):

    task_id: str = Field(
        default_factory=lambda: uuid4().hex
    )

    title: str = Field(min_length=1, max_length=200)

    description: str = Field(
        min_length=1,
        max_length=12000,
    )

    assigned_agent_id: str

    depends_on: list[str] = Field(
        default_factory=list
    )

    status: TaskStatus = TaskStatus.AWAITING_APPROVAL

    risk_level: RiskLevel = RiskLevel.MEDIUM

    requires_approval: bool = True

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


class TaskPlan(BaseModel):

    plan_id: str = Field(
        default_factory=lambda: uuid4().hex
    )

    objective: str = Field(
        min_length=1,
        max_length=2000,
    )

    tasks: list[PlannedTask]

    status: TaskStatus = TaskStatus.AWAITING_APPROVAL

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
