
from functools import lru_cache
from typing import Literal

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

    # AI provider: Claude only
    llm_provider: Literal["anthropic"] = "anthropic"

    # Anthropic
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-5-6"


@lru_cache
def get_settings() -> Settings:
    return Settings()
