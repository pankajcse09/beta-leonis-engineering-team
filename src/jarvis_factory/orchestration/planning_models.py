from pydantic import BaseModel, ConfigDict, Field

from jarvis_factory.orchestration.models import RiskLevel


class ProposedTask(BaseModel):
    """One task proposed by the AI planner."""

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(
        pattern=r"^[a-zA-Z0-9_-]{1,80}$"
    )

    title: str = Field(
        min_length=3,
        max_length=200,
    )

    description: str = Field(
        min_length=10,
        max_length=4000,
    )

    assigned_agent_id: str

    depends_on: list[str] = Field(
        default_factory=list
    )

    risk_level: RiskLevel = RiskLevel.MEDIUM


class PlanProposal(BaseModel):
    """Validated AI-generated task plan."""

    model_config = ConfigDict(extra="forbid")

    tasks: list[ProposedTask] = Field(
        min_length=1,
        max_length=20,
    )
