
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "Beta Leonis"
    app_env: str = "development"
    log_level: str = "INFO"

    # Server
    host: str = "127.0.0.1"
    port: int = 8000

    # Persistent memory
    database_path: str = "data/beta-leonis.db"
    workflow_checkpoint_path: str = "data/beta-leonis-workflows.db"
    task_queue_database_path: str = "data/beta-leonis-tasks.db"

    # Agent workspaces. Defaults to <project>/workspaces.
    workspace_root: str | None = None

    # Claude-only configuration (conversational /api/v1/chat only).
    llm_provider: str = "anthropic"
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-5"

    # Interactive Claude Code CLI.
    # Absolute path to the Claude Code executable. When empty, the
    # executable named "claude" is resolved from PATH at startup.
    claude_executable: str | None = None

    # Maximum simultaneously running interactive Claude Code sessions
    # per kind (planning / task execution).
    max_planning_sessions: int = 1
    max_execution_sessions: int = 1

    # Browser origins allowed to call state-changing endpoints and
    # to open terminal WebSockets.
    dashboard_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # The original SDK-based Developer execution path runs Claude
    # non-interactively with pre-approved tools. It is disabled in
    # favour of interactive, human-supervised Claude Code sessions.
    legacy_sdk_execution_enabled: bool = False

    # Workflow for newly imported plans: "gated_auto" (plan approval →
    # Product Manager → requirements approval → automatic Architect,
    # Developer, Code Reviewer and QA tasks → manual DevOps) or
    # "manual" (every task dispatched and completed by hand).
    default_workflow_mode: str = "gated_auto"

    # An automatic task is finished once RESULT.md ends with
    # "BETA-LEONIS-STATUS: COMPLETE" and the terminal has been quiet this long.
    auto_complete_idle_seconds: float = 20.0
    auto_chain_poll_seconds: float = 3.0

    # Business Planning / Requirements Review: headless Claude Code calls
    # (print mode, all tools disabled).
    headless_max_concurrency: int = 2
    business_turn_timeout_seconds: float = 300.0
    requirements_timeout_seconds: float = 900.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
