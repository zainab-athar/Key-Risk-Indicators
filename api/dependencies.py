"""Composition root. Collaborators are constructed once here and injected everywhere else.

FastAPI's `Depends` resolves these per request, but the objects they return are the SAME
singletons built at import: services are stateless apart from their injected providers, so
sharing them avoids rebuilding a settings object on every call. The one deliberately
per-request thing is the database connection, created inside `BaseService.connection()`.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from core import db as dbmod
from core.llm import make_llm

from api.services.cache import InMemorySearchResultStore, SearchResultStore
from api.services.catalogue import (DataQualityService, DuplicateService, HealthService,
                                    IndicatorService, StatusService)
from api.services.review import ReviewService
from api.services.search import SearchService
from api.services.thresholds import ThresholdService
from api.services.tracking import TrackingService
from api.security import Authenticator, RateLimiter
from api.settings import ApiSettings, api_settings

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TRACKER_PATH = os.path.join(_ROOT, "steps.json")


@lru_cache(maxsize=1)
def get_settings() -> ApiSettings:
    return api_settings()


def _connection_provider() -> Any:
    """A fresh connection per call. pymysql connections are not thread-safe to share."""
    return dbmod.connect()


def _llm_provider() -> Any:
    return make_llm(get_settings().llm)


@lru_cache(maxsize=1)
def get_authenticator() -> Authenticator:
    """Built once, so the open-mode warning is logged at startup rather than per request."""
    return Authenticator()


@lru_cache(maxsize=1)
def get_rate_limiter() -> RateLimiter:
    settings = get_settings()
    return RateLimiter(limit=settings.model_calls_per_window,
                       window_seconds=settings.rate_limit_window_seconds)


@lru_cache(maxsize=1)
def get_search_cache() -> SearchResultStore:
    settings = get_settings()
    return InMemorySearchResultStore(
        ttl_seconds=settings.search_cache_ttl_seconds,
        max_entries=settings.search_cache_max_entries,
    )


@lru_cache(maxsize=1)
def get_health_service() -> HealthService:
    return HealthService(_connection_provider, get_settings(), get_search_cache())


@lru_cache(maxsize=1)
def get_status_service() -> StatusService:
    return StatusService(_TRACKER_PATH)


@lru_cache(maxsize=1)
def get_indicator_service() -> IndicatorService:
    return IndicatorService(_connection_provider)


@lru_cache(maxsize=1)
def get_data_quality_service() -> DataQualityService:
    return DataQualityService(_connection_provider)


@lru_cache(maxsize=1)
def get_duplicate_service() -> DuplicateService:
    return DuplicateService(_connection_provider, _llm_provider)


@lru_cache(maxsize=1)
def get_search_service() -> SearchService:
    return SearchService(_connection_provider, _llm_provider, get_search_cache())


@lru_cache(maxsize=1)
def get_review_service() -> ReviewService:
    return ReviewService(_connection_provider, get_search_cache())


@lru_cache(maxsize=1)
def get_threshold_service() -> ThresholdService:
    return ThresholdService(_connection_provider, _llm_provider)


@lru_cache(maxsize=1)
def get_tracking_service() -> TrackingService:
    return TrackingService(_connection_provider)
