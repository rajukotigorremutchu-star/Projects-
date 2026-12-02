"""Runtime configuration, loaded from environment variables (or a .env file)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Storage. SQLite and an in-memory Redis stand-in are used when these are unset,
    # so tests and quick local runs need no infrastructure.
    database_url: str = "sqlite:///./payments.db"
    redis_url: str | None = None

    # Model
    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: str = "medium"
    anthropic_max_tokens: int = 16000
    enable_refusal_fallback: bool = True

    # Agent guardrails
    max_tool_calls: int = 8
    max_turns: int = 10
    tool_retry_attempts: int = 3
    tool_retry_base_delay_s: float = 0.2
    max_question_chars: int = 2000
    max_tool_result_chars: int = 6000

    # Human-in-the-loop
    approval_ttl_s: int = 24 * 3600
    refund_auto_deny_above: float = 10_000.0

    # Mock API fault injection (fraction of calls that raise a transient error)
    mock_transient_error_rate: float = 0.0

    # Tool-result cache
    cache_ttl_s: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
