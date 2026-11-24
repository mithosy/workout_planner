"""Application settings, read from the environment (see .env.example at the repo root)."""

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RecognitionMode = Literal["roboflow", "vision", "both", "none"]


def resolve_recognition_mode(
    wanted: Literal["roboflow", "vision", "both"] | None, has_vision: bool, has_roboflow: bool
) -> RecognitionMode:
    """Which recogniser(s) run (#77), from the setting and what is actually configured.

    Pure, so the route can apply it to the injected clients and the settings to the keys."""
    if wanted == "vision":
        has_roboflow = False
    elif wanted == "roboflow":
        has_vision = False
    if has_vision and has_roboflow:
        return "both" if wanted == "both" else "vision"
    if has_vision:
        return "vision"
    if has_roboflow:
        return "roboflow"
    return "none"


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
    # --- accounts (#72). The first admin is created from these two variables when the users
    # table is empty; afterwards users are managed on the admin page and the variables may stay
    # (they are ignored) or be removed. The password is read from the environment only and
    # never logged or returned.
    admin_username: str | None = Field(default=None, description="First admin's username.")
    admin_password: SecretStr | None = Field(
        default=None, description="First admin's password (>= 10 characters)."
    )
    cookie_name: str = "awp_access"
    access_token_ttl_days: int = Field(default=30, ge=1, le=365)
    cookie_samesite: Literal["auto", "lax", "strict", "none"] = Field(
        default="auto",
        description=(
            "SameSite attribute of the access cookie. auto = none in production (frontend and "
            "API on different sites, as on Vercel + Render) and lax otherwise. Set lax when both "
            "are served from one origin, as on the VPS (deploy/vps). none always implies Secure."
        ),
    )

    # --- optional AI reranking (#4). CI and tests never call a live provider. ---
    ai_provider: Literal["claude", "openai", "mock", "none"] = Field(
        default="claude",
        description=(
            "claude = live Claude API, openai = live OpenAI API (both need AWP_AI_API_KEY; "
            "without it hybrid requests fall back to rules with reason no_key); mock = "
            "deterministic stand-in for integration checks only; none = hybrid always falls back."
        ),
    )
    ai_api_key: str | None = Field(
        default=None,
        description=(
            "The selected provider's API key (Claude or OpenAI). Never committed, logged or "
            "returned."
        ),
    )
    ai_model: str = Field(
        default="claude-opus-5-5",
        description=(
            "Model id of the selected provider, recorded in every hybrid response. Set a GPT "
            "model when AWP_AI_PROVIDER=openai."
        ),
    )
    ai_timeout_seconds: float = Field(default=15.0, ge=1.0, le=60.0)

    # --- optional photo-based equipment recognition (#50): Roboflow hosted inference. The key
    # never leaves the backend; without it the endpoint answers 503 and the sheet stays manual.
    # Both spellings are accepted so the provider's own variable name works too.
    roboflow_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AWP_ROBOFLOW_API_KEY", "ROBOFLOW_API_KEY"),
        description="Never committed, logged or returned.",
    )
    roboflow_model_id: str = Field(
        default="gym-equipment-ersfc-ae34r/1",
        validation_alias=AliasChoices("AWP_ROBOFLOW_MODEL_ID", "ROBOFLOW_MODEL_ID"),
        description="Roboflow Universe model (project/version); recorded in every response.",
    )
    roboflow_api_url: str = Field(
        default="https://serverless.roboflow.com",
        description="Hosted inference endpoint; one POST per photo.",
    )
    roboflow_timeout_seconds: float = Field(default=20.0, ge=1.0, le=60.0)
    recognition_confidence: float = Field(
        default=0.4,
        ge=0.05,
        le=0.95,
        description=(
            "Detections below this confidence are not shown. PROVISIONAL: the provider default; "
            "tune it with evaluation/equipment_recognition once labelled photos exist."
        ),
    )
    recognition_max_upload_mb: int = Field(default=10, ge=1, le=20)
    recognition_rate_limit_per_minute: int = Field(default=20, ge=1, le=600)

    # --- #77: which recogniser answers "Identify equipment from photo". The vision model is the
    # configured AI provider (AWP_AI_PROVIDER + AWP_AI_API_KEY) asked to name items from the app's
    # own equipment vocabulary; the Roboflow detector stays available on its own or alongside.
    recognition_provider: Literal["roboflow", "vision", "both"] | None = Field(
        default=None,
        description=(
            "roboflow | vision | both. Unset (default) = vision when an AI key exists, else "
            "roboflow when its key exists, else recognition is off. A chosen provider without "
            "its key is skipped, so `both` with one key behaves like that one."
        ),
    )
    recognition_vision_model: str | None = Field(
        default=None,
        description="Vision-capable model of the AI provider; defaults to AWP_AI_MODEL.",
    )
    recognition_vision_timeout_seconds: float = Field(default=30.0, ge=1.0, le=120.0)

    @field_validator("recognition_provider", mode="before")
    @classmethod
    def _blank_is_auto(cls, value: object) -> object:
        if isinstance(value, str) and value.strip().lower() in ("", "auto"):
            return None
        return value

    @property
    def vision_configured(self) -> bool:
        return self.ai_provider in ("claude", "openai") and bool(self.ai_api_key)

    @property
    def recognition_vision_model_id(self) -> str:
        return self.recognition_vision_model or self.ai_model

    @property
    def effective_recognition_provider(self) -> RecognitionMode:
        return resolve_recognition_mode(
            self.recognition_provider, self.vision_configured, bool(self.roboflow_api_key)
        )

    @property
    def recognition_configured(self) -> bool:
        return self.effective_recognition_provider != "none"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def admin_configured(self) -> bool:
        return bool(self.admin_username and self.admin_password)

    @property
    def effective_cookie_samesite(self) -> Literal["lax", "strict", "none"]:
        if self.cookie_samesite == "auto":
            return "none" if self.is_production else "lax"
        return self.cookie_samesite

    @property
    def cookie_secure(self) -> bool:
        """Secure in production and whenever SameSite=None (browsers require it)."""
        return self.is_production or self.effective_cookie_samesite == "none"


@lru_cache
def get_settings() -> Settings:
    return Settings()
