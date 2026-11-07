"""Application settings, read from the environment (see .env.example at the repo root)."""

from functools import lru_cache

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
