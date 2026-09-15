"""API configuration. One typed, fail-fast settings object.

core/config.py already owns the LLM, database and tuning settings that the stages read.
This composes those rather than re-reading the environment, so there is exactly one place
that touches `os.environ` per concern and no scattered `os.getenv` calls.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Final

from core.config import (DBSettings, DedupeSettings, LLMSettings, RankingSettings,
                         db_settings, dedupe_settings, llm_settings, ranking_settings)

_DEFAULT_TITLE: Final[str] = "CIB STRM - Indicator & Threshold Agent API"
_DEFAULT_VERSION: Final[str] = "1.0.0"


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer, got {raw!r}") from exc


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_list(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class ApiSettings:
    """Everything the HTTP layer needs, resolved once at startup.

    Frozen so a request handler cannot mutate configuration mid-flight.
    """

    title: str = _DEFAULT_TITLE
    version: str = _DEFAULT_VERSION
    root_path: str = os.environ.get("API_ROOT_PATH", "")
    cors_origins: list[str] = field(default_factory=lambda: _env_list("API_CORS_ORIGINS", ["*"]))

    # Search results are held briefly so a review can reference the EXACT shortlist the
    # model produced. Re-running the search would return different scores and wording, and
    # an audit trail that cannot reproduce its own evidence is worthless.
    search_cache_ttl_seconds: int = _env_int("API_SEARCH_CACHE_TTL", 3600)
    search_cache_max_entries: int = _env_int("API_SEARCH_CACHE_MAX", 200)

    # /docs and /redoc. Off in production is a reasonable default to override.
    enable_docs: bool = _env_bool("API_ENABLE_DOCS", True)

    # Rate limit for the MODEL-BACKED routes only (/api/search, /api/duplicates/scan).
    # These are a cost surface, not just an audit one: one search is one model call and one
    # duplicate scan is roughly a dozen. Counted per principal.
    model_calls_per_window: int = _env_int("API_MODEL_CALLS_PER_WINDOW", 30)
    rate_limit_window_seconds: int = _env_int("API_RATE_LIMIT_WINDOW", 60)

    # composed domain settings - not re-read from the environment here
    llm: LLMSettings = field(default_factory=llm_settings)
    db: DBSettings = field(default_factory=db_settings)
    ranking: RankingSettings = field(default_factory=ranking_settings)
    dedupe: DedupeSettings = field(default_factory=dedupe_settings)

    def validate(self) -> "ApiSettings":
        """Fail fast on anything that would only surface as a 500 on first request."""
        problems: list[str] = []
        if not self.db.host or not self.db.database:
            problems.append("KRI_DB_HOST and KRI_DB_NAME must be set")
        if self.search_cache_ttl_seconds < 1:
            problems.append("API_SEARCH_CACHE_TTL must be >= 1")
        if self.search_cache_max_entries < 1:
            problems.append("API_SEARCH_CACHE_MAX must be >= 1")
        if problems:
            raise RuntimeError("Invalid API configuration: " + "; ".join(problems))
        return self


def api_settings() -> ApiSettings:
    """The single entry point for API configuration."""
    return ApiSettings().validate()
