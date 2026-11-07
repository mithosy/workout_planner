"""Build the reranker from settings. Tests may install an override provider."""

from __future__ import annotations

from app.ai.provider import ClaudeProvider, MockProvider, Provider
from app.ai.reranker import Reranker, make_reranker
from app.config import Settings

_override: Provider | None = None
_override_set = False


def set_provider_override(provider: Provider | None, *, active: bool = True) -> None:
    """Tests only: force a provider (or None for 'unavailable'); active=False clears it."""
    global _override, _override_set
    _override, _override_set = provider, active


def reranker_from_settings(settings: Settings) -> Reranker:
    if _override_set:
        return make_reranker(_override, unavailable_reason="disabled")
    if settings.ai_provider == "none":
        return make_reranker(None, unavailable_reason="disabled")
    if settings.ai_provider == "mock":
        return make_reranker(MockProvider())
    if not settings.ai_api_key:
        return make_reranker(None, unavailable_reason="no_key")
    return make_reranker(
        ClaudeProvider(
            api_key=settings.ai_api_key,
            model=settings.ai_model,
            timeout_seconds=settings.ai_timeout_seconds,
        )
    )
