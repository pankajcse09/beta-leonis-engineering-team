from pydantic import BaseModel, ConfigDict, Field


class AgentDefinition(BaseModel):
    """Defines the responsibility and permissions of an agent."""

    model_config = ConfigDict(frozen=True)

    agent_id: str
    display_name: str
    role: str
    mission: str

    capabilities: tuple[str, ...] = Field(
        default_factory=tuple
    )

    allowed_actions: tuple[str, ...] = Field(
        default_factory=tuple
    )

    execution_enabled: bool = False
