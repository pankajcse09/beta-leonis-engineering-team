from jarvis_factory.agents.specialist_agent import (
    SpecialistAgent,
    SPECIALIST_POLICIES,
)


def create_all_specialists(
    execution_enabled: bool = False,
) -> dict[str, SpecialistAgent]:
    """Build all specialist agents with controlled permissions."""

    return {
        agent_id: SpecialistAgent(
            agent_id=agent_id,
            execution_enabled=execution_enabled,
        )
        for agent_id in SPECIALIST_POLICIES
    }


def get_specialist_ids() -> list[str]:
    return list(SPECIALIST_POLICIES.keys())
