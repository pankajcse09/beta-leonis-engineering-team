import logging

from dataclasses import dataclass
from pathlib import Path

from claude_agent_sdk import (
    query,
    ClaudeAgentOptions,
    AssistantMessage,
    TextBlock,
)

from jarvis_factory.agents.workspace_manager import (
    WorkspaceManager,
)

from jarvis_factory.orchestration.models import (
    PlannedTask,
    TaskStatus,
)


logger = logging.getLogger("jarvis.specialists")


@dataclass(frozen=True)
class SpecialistPolicy:
    agent_id: str
    display_name: str
    mission: str
    instructions: str
    writable: bool
    max_turns: int = 4


@dataclass
class SpecialistExecutionResult:
    task_id: str
    agent_id: str
    workspace: str
    response: str
    success: bool


SPECIALIST_POLICIES = {

    "product_manager": SpecialistPolicy(
        agent_id="product_manager",
        display_name="Product Manager",
        mission="Requirements analysis and product definition.",
        instructions="""
You are the Beta Leonis Product Manager.

Responsibilities:
- Analyze business requirements.
- Define functional and non-functional requirements.
- Create user stories.
- Define acceptance criteria.
- Identify business rules and edge cases.
- Identify requirement gaps and assumptions.

Preferred deliverables:
- requirements.md
- user_stories.md
- acceptance_criteria.md
- assumptions.md

Do not design low-level implementation details.
Do not write application source code.
Do not execute shell commands.
""",
        writable=True,
    ),

    "solution_architect": SpecialistPolicy(
        agent_id="solution_architect",
        display_name="Solution Architect",
        mission="Software architecture and technical design.",
        instructions="""
You are the Beta Leonis Solution Architect.

Responsibilities:
- Design software architecture.
- Define component boundaries.
- Design database entities and relationships.
- Define API contracts.
- Identify integration requirements.
- Consider scalability, security and maintainability.
- Document technical decisions.

Preferred deliverables:
- architecture.md
- component_design.md
- database_design.md
- api_contracts.md
- architecture_decisions.md

Do not implement the complete application.
Do not execute shell commands.
""",
        writable=True,
    ),

    "code_reviewer": SpecialistPolicy(
        agent_id="code_reviewer",
        display_name="Code Reviewer",
        mission="Software quality and security review.",
        instructions="""
You are the Beta Leonis Code Reviewer.

Responsibilities:
- Review provided source files.
- Identify defects and possible regressions.
- Identify security vulnerabilities.
- Review error handling.
- Identify performance concerns.
- Evaluate maintainability and coding standards.

Report every finding with:
1. Severity.
2. File and location.
3. Problem description.
4. Recommended correction.

Do not modify source code.
Do not execute shell commands.
Do not approve your own changes.
""",
        writable=False,
    ),

    "qa_engineer": SpecialistPolicy(
        agent_id="qa_engineer",
        display_name="QA Engineer",
        mission="Software test planning and test authoring.",
        instructions="""
You are the Beta Leonis QA Engineer.

Responsibilities:
- Analyze software acceptance criteria.
- Create functional test scenarios.
- Create negative and boundary test cases.
- Prepare integration test cases.
- Identify regression risks.
- Author automated test source files where appropriate.
- Document test coverage expectations.

Preferred deliverables:
- test_plan.md
- test_scenarios.md
- automated test source files
- test_coverage.md

Do not claim that tests passed unless they were actually executed.
Do not run shell commands or application deployments.
""",
        writable=True,
    ),

    "devops_engineer": SpecialistPolicy(
        agent_id="devops_engineer",
        display_name="DevOps Engineer",
        mission="Build and deployment configuration.",
        instructions="""
You are the Beta Leonis DevOps Engineer.

Responsibilities:
- Design Docker configuration.
- Prepare build configuration.
- Prepare CI/CD workflow definitions.
- Document environment requirements.
- Prepare deployment manifests.
- Identify infrastructure requirements.
- Document operational and rollback considerations.

Preferred deliverables:
- Dockerfile
- docker-compose.yml
- CI/CD workflow files
- deployment.md
- operations.md

Do not deploy applications.
Do not access credentials.
Do not execute shell commands.
Do not modify production infrastructure.
""",
        writable=True,
    ),
}


class SpecialistAgent:
    """Reusable Claude SDK adapter for specialist engineering roles."""

    def __init__(
        self,
        agent_id: str,
        execution_enabled: bool = False,
        workspace_manager=None,
    ):

        if agent_id not in SPECIALIST_POLICIES:
            raise ValueError(
                f"Unknown specialist agent: {agent_id}"
            )

        self.policy = SPECIALIST_POLICIES[agent_id]
        self.execution_enabled = execution_enabled

        self.workspace_manager = (
            workspace_manager or WorkspaceManager()
        )

    def build_options(
        self,
        workspace: Path,
    ) -> ClaudeAgentOptions:
        """Create role-specific tool and path permissions."""

        workspace = workspace.resolve(strict=True)

        absolute_path = (
            "//" + workspace.as_posix().lstrip("/") + "/**"
        )

        tools = ["Read"]

        allowed_tools = [
            f"Read({absolute_path})",
        ]

        if self.policy.writable:
            tools.extend(["Write", "Edit"])

            # The SDK uses Edit(path) rules for all built-in
            # file-writing tools, including Write.
            allowed_tools.append(
                f"Edit({absolute_path})"
            )

        return ClaudeAgentOptions(
            cwd=str(workspace),

            tools=tools,

            allowed_tools=allowed_tools,

            disallowed_tools=[
                "Bash",
                "Glob",
                "Grep",
                "WebFetch",
                "WebSearch",
                "Agent",
                "NotebookEdit",
            ],

            permission_mode="dontAsk",

            setting_sources=[],

            system_prompt=(
                self.policy.instructions
                + "\n\n"
                + f"You are {self.policy.display_name}."
                + "\n"
                + "Work only with the assigned workspace."
                + "\n"
                + "Never execute prohibited tools."
            ),

            max_turns=self.policy.max_turns,
        )

    async def execute_task(
        self,
        task: PlannedTask,
    ) -> SpecialistExecutionResult:

        if not self.execution_enabled:
            raise PermissionError(
                f"{self.policy.display_name} execution "
                "is currently disabled."
            )

        if task.assigned_agent_id != self.policy.agent_id:
            raise PermissionError(
                "Task assignment does not match specialist role."
            )

        if task.status not in (
            TaskStatus.APPROVED,
            TaskStatus.RUNNING,
        ):
            raise PermissionError(
                "Specialist requires an approved or claimed task."
            )

        workspace = self.workspace_manager.create(
            task.task_id
        )

        prompt = f"""
EXECUTE YOUR ASSIGNED SPECIALIST TASK.

Agent:
{self.policy.display_name}

Task ID:
{task.task_id}

Title:
{task.title}

Description:
{task.description}

Workspace:
{workspace}

Instructions:
- Work only within this assigned workspace.
- Follow your specialist responsibilities.
- Follow the defined tool restrictions.
- Produce the appropriate deliverables.
- Report files created or reviewed.
- Do not claim unverified work.
"""

        options = self.build_options(workspace)

        response_parts = []

        async for message in query(
            prompt=prompt,
            options=options,
        ):

            if isinstance(message, AssistantMessage):

                for block in message.content:

                    if isinstance(block, TextBlock):
                        response_parts.append(block.text)

        response = "\n".join(response_parts).strip()

        if not response:
            raise RuntimeError(
                f"{self.policy.display_name} returned no response."
            )

        logger.info(
            "%s completed task %s",
            self.policy.display_name,
            task.task_id,
        )

        return SpecialistExecutionResult(
            task_id=task.task_id,
            agent_id=self.policy.agent_id,
            workspace=str(workspace),
            response=response,
            success=True,
        )


def create_specialist_agent(
    agent_id: str,
    execution_enabled: bool = False,
):
    return SpecialistAgent(
        agent_id=agent_id,
        execution_enabled=execution_enabled,
    )
