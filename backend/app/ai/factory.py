"""Build the reranker from settings. Tests may install an override provider."""

from __future__ import annotations

import logging
import re

from app.ai.provider import ClaudeProvider, MockProvider, OpenAIProvider, Provider
from app.ai.reranker import Reranker, make_reranker
from app.config import Settings

log = logging.getLogger("awp.ai")

LIVE_PROVIDERS = {"claude": ClaudeProvider, "openai": OpenAIProvider}

_override: Provider | None = None
_override_set = False


def set_provider_override(provider: Provider | None, *, active: bool = True) -> None:
    """Tests only: force a provider (or None for 'unavailable'); active=False clears it."""
    global _override, _override_set
    _override, _override_set = provider, active


def live_provider_from_settings(settings: Settings) -> Provider:
    """The configured live provider (Claude or OpenAI). Raises ValueError when the settings do
    not select one or carry no key; the evaluation runner's `--live` arm uses this too."""
    cls = LIVE_PROVIDERS.get(settings.ai_provider)
    if cls is None:
        raise ValueError(f"AWP_AI_PROVIDER={settings.ai_provider} is not a live provider")
    if not settings.ai_api_key:
        raise ValueError("no_key")
    looks_like = _model_family(settings.ai_model)
    if looks_like and looks_like != settings.ai_provider:
        log.warning(
            "ai model %s looks like a %s model but AWP_AI_PROVIDER=%s; hybrid requests will fall "
            "back with provider_error",
            settings.ai_model,
            looks_like,
            settings.ai_provider,
        )
    return cls(
        api_key=settings.ai_api_key,
        model=settings.ai_model,
        timeout_seconds=settings.ai_timeout_seconds,
    )


def _model_family(model: str) -> str | None:
    """Which provider a model id looks like (claude-*, gpt-* or OpenAI's o-series), else None."""
    if model.startswith("claude-"):
        return "claude"
    if model.startswith("gpt-") or re.match(r"^o\d", model):
        return "openai"
    return None


def provider_from_settings(settings: Settings) -> tuple[Provider | None, str]:
    """(provider or None, unavailable reason) exactly as the reranker reports it."""
    if settings.ai_provider == "none":
        return None, "disabled"
    if settings.ai_provider == "mock":
        return MockProvider(), ""
    if not settings.ai_api_key:
        return None, "no_key"
    return live_provider_from_settings(settings), ""


def reranker_from_settings(settings: Settings) -> Reranker:
    if _override_set:
        return make_reranker(_override, unavailable_reason="disabled")
    provider, reason = provider_from_settings(settings)
    return make_reranker(provider, unavailable_reason=reason or "disabled")
