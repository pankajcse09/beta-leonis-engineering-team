from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CreatePlanRequest(BaseModel):
    """Plan Builder request. Only ``objective`` is required."""

    model_config = ConfigDict(extra="forbid")

    objective: str = Field(
        min_length=5,
        max_length=2000,
    )

    project_name: str | None = Field(default=None, max_length=120)
    technology_stack: str | None = Field(default=None, max_length=500)
    programming_language: str | None = Field(default=None, max_length=120)
    framework: str | None = Field(default=None, max_length=200)
    database: str | None = Field(default=None, max_length=200)
    architecture_requirements: str | None = Field(default=None, max_length=2000)
    testing_requirements: str | None = Field(default=None, max_length=2000)
    deployment_requirements: str | None = Field(default=None, max_length=2000)
    additional_constraints: str | None = Field(default=None, max_length=2000)

    def project_details(self) -> dict[str, str]:
        return {
            key: value.strip()
            for key, value in self.model_dump(exclude={"objective"}).items()
            if isinstance(value, str) and value.strip()
        }


class ImportPlanRequest(BaseModel):
    planning_id: str = Field(min_length=1, max_length=64)
    # Optional when a persisted planning session exists.
    objective: str | None = Field(default=None, max_length=2000)
    plan_json: dict[str, Any] | str | None = None


class ApprovalRequest(BaseModel):
    comment: str | None = Field(
        default=None,
        max_length=1000,
    )


class OrchestrationResponse(BaseModel):
    run_id: str
    objective: str
    status: str
    pending_approval: bool
    execution_status: str
    plan: dict[str, Any] | None = None


class PrepareExecutionRequest(BaseModel):
    # Explicit human acknowledgement for high / critical risk tasks
    # and for agents whose work is sensitive (DevOps).
    acknowledge_sensitive: bool = False


class SubmitResultRequest(BaseModel):
    result_summary: str = Field(min_length=10, max_length=8000)


class FailTaskRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


class CancelExecutionRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class RequirementsApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(default=None, max_length=2000)


class RequirementsChangesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=5, max_length=2000)


class AutoChainPauseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)
