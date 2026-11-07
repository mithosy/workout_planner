"""Application settings, read from the environment (see .env.example at the repo root)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AWP_", env_file=".env", extra="ignore")

    app_name: str = "AI Workout Planner"
    environment: str = Field(default="development", description="development | test | production")
    database_url: str = Field(
        default="sqlite:///./data/awp.db",
        description="SQLAlchemy URL. In production point it at a durable mounted volume.",
    )
    cors_origins: list[str] = Field(
        default=["http://localhost:3000"],
        description="Exact browser origins allowed to call the API.",
    )
    access_secret: str | None = Field(
        default=None,
        description=(
            "Single-user write gate secret. Required in production; when unset outside "
            "production the gate is disabled for local development."
        ),
    )
    cookie_name: str = "awp_access"
    access_token_ttl_days: int = Field(default=30, ge=1, le=365)

    # --- optional AI reranking (#4). CI and tests never call a live provider. ---
    ai_provider: Literal["claude", "mock", "none"] = Field(
        default="claude",
        description=(
            "claude = live Claude API (needs AWP_AI_API_KEY; without it hybrid requests fall "
            "back to rules with reason no_key); mock = deterministic stand-in for integration "
            "checks only; none = hybrid always falls back."
        ),
    )
    ai_api_key: str | None = Field(default=None, description="Never committed, logged or returned.")
    ai_model: str = Field(
        default="claude-opus-5-5", description="Recorded in every hybrid response."
    )
    ai_timeout_seconds: float = Field(default=15.0, ge=1.0, le=60.0)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def gate_enabled(self) -> bool:
        return self.is_production or bool(self.access_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
