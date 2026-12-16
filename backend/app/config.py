from pathlib import Path
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Hard-locked workspace paths that neither Context Indexer nor Worktree/Patch Integrator may touch
HARD_PROTECTED_PATHS: frozenset[str] = frozenset({"frames"})

DEFAULT_EXCLUDED_DIRS: tuple[str, ...] = (
    "frames",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".vite",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AI Dev Team — Multi-Agent Orchestrator"
    app_version: str = "0.2.0"
    host: str = "127.0.0.1"
    port: int = 8000

    # Storage & Out-of-Tree Worktree Staging
    database_path: Path = Field(default=Path("orchestrator.db"))
    default_workspace: Path = Field(default=Path("C:/newexperiment"))
    worktree_staging_root: Path = Field(
        default_factory=lambda: Path.home() / ".ai-orchestrator" / "worktrees"
    )
    keyring_service_name: str = "ai-dev-orchestrator"

    # Optional Env Fallback Keys (Wrapped in SecretStr; never serialized to JSON/logs)
    anthropic_api_key: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    openai_api_key: SecretStr = SecretStr("")

    # Configurable Default Model Identifiers
    anthropic_default_model: str = "claude-sonnet-4-20250514"
    gemini_default_model: str = "gemini-3.5-flash-lite"
    openai_default_model: str = "gpt-4o-mini"

    # Orchestration, Rate Limits & Safety Controls
    max_turns_per_task: int = 6
    max_review_rounds: int = 1
    request_timeout_seconds: float = 90.0
    max_retries: int = 2
    daily_cost_limit_usd: float = 10.0
    default_permission_level: int = 2
    use_mock_providers: bool = False
    allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "https://gurubankai11.github.io",
        ]
    )


settings = Settings()
