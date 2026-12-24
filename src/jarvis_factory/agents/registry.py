from jarvis_factory.agents.models import AgentDefinition


DEFAULT_AGENTS = (
    AgentDefinition(
        agent_id="product_manager",
        display_name="Product Manager",
        role="Requirements Management",
        mission="Convert business requirements into clear, "
                "testable software requirements.",
        capabilities=(
            "requirements_analysis",
            "user_stories",
            "acceptance_criteria",
            "task_decomposition",
        ),
        allowed_actions=(
            "read_project",
            "create_requirements",
        ),
    ),

    AgentDefinition(
        agent_id="solution_architect",
        display_name="Solution Architect",
        role="Solution Architecture",
        mission="Design scalable, secure and maintainable "
                "software architectures.",
        capabilities=(
            "system_design",
            "architecture",
            "database_design",
            "api_design",
            "architecture_decisions",
        ),
        allowed_actions=(
            "read_project",
            "create_architecture_documents",
        ),
    ),

    AgentDefinition(
        agent_id="developer",
        display_name="Software Developer",
        role="Software Engineering",
        mission="Implement application features and write "
                "maintainable production-quality code.",
        capabilities=(
            "backend_development",
            "frontend_development",
            "api_development",
            "unit_testing",
            "refactoring",
        ),
        allowed_actions=(
            "read_project",
            "write_workspace",
            "run_unit_tests",
        ),
    ),

    AgentDefinition(
        agent_id="code_reviewer",
        display_name="Code Reviewer",
        role="Code Quality and Security",
        mission="Review source code for defects, security "
                "issues and maintainability.",
        capabilities=(
            "code_review",
            "security_review",
            "quality_analysis",
            "design_review",
        ),
        allowed_actions=(
            "read_project",
            "review_source_code",
        ),
    ),

    AgentDefinition(
        agent_id="qa_engineer",
        display_name="QA Engineer",
        role="Quality Assurance",
        mission="Validate application behavior through "
                "automated and manual testing.",
        capabilities=(
            "test_planning",
            "integration_testing",
            "regression_testing",
            "api_testing",
            "test_reporting",
        ),
        allowed_actions=(
            "read_project",
            "run_tests",
            "create_test_reports",
        ),
    ),

    AgentDefinition(
        agent_id="devops_engineer",
        display_name="DevOps Engineer",
        role="Build and Deployment",
        mission="Manage reproducible builds, CI/CD and "
                "deployment infrastructure.",
        capabilities=(
            "docker",
            "ci_cd",
            "build_automation",
            "deployment_configuration",
            "infrastructure",
        ),
        allowed_actions=(
            "read_project",
            "create_build_configuration",
            "run_builds",
        ),
    ),
)


class AgentRegistry:
    """Central registry for all Beta Leonis engineering agents."""

    def __init__(self):
        self._agents = {
            agent.agent_id: agent
            for agent in DEFAULT_AGENTS
        }

    def list_agents(self) -> list[AgentDefinition]:
        return list(self._agents.values())

    def get_agent(self, agent_id: str) -> AgentDefinition:
        try:
            return self._agents[agent_id]
        except KeyError as exc:
            raise KeyError(
                f"Unknown Beta Leonis agent: {agent_id}"
            ) from exc

    def find_by_capability(
        self,
        capability: str,
    ) -> list[AgentDefinition]:

        target = capability.casefold()

        return [
            agent
            for agent in self._agents.values()
            if target in {
                item.casefold()
                for item in agent.capabilities
            }
        ]

    def agent_count(self) -> int:
        return len(self._agents)
