"""Shared service plumbing: connection handling and provider protocols.

Collaborators are injected into constructors and wired once at startup (see
api/dependencies.py). No service reaches for a global connection or builds its own model
client mid-request, which is what makes them testable with a fake provider.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Protocol

from api.errors import DependencyUnavailableError, SetupRequiredError

_log = logging.getLogger("api.services")


class ConnectionProvider(Protocol):
    """Returns a fresh DB-API connection. Callable so it can be faked in tests."""

    def __call__(self) -> Any: ...


class LlmProvider(Protocol):
    """Returns an object exposing chat_json(); see core.llm.LLMClient."""

    def __call__(self) -> Any: ...


class BaseService:
    """Base for every service that talks to the database.

    `connection()` is a context manager so each request gets its own connection and closes
    it deterministically - pymysql connections are not safe to share across threads, and
    uvicorn runs sync handlers in a thread pool.
    """

    def __init__(self, connection_provider: ConnectionProvider) -> None:
        self._connection_provider = connection_provider

    @contextmanager
    def connection(self) -> Iterator[Any]:
        try:
            conn = self._connection_provider()
        except Exception as exc:  # noqa: BLE001 - mapped to 503 at the edge
            _log.error("database connection failed: %s: %s", type(exc).__name__, exc)
            raise DependencyUnavailableError("The database is not reachable.") from exc
        try:
            yield conn
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - closing must never mask the real error
                _log.warning("failed to close a database connection", exc_info=True)

    @staticmethod
    def require_review_tables(conn: Any) -> None:
        from stage3_review import store as review_store

        if not review_store.tables_ready(conn):
            raise SetupRequiredError()

    @staticmethod
    def require_threshold_tables(conn: Any) -> None:
        from stage4_thresholds import store as threshold_store

        if not threshold_store.tables_ready(conn):
            raise SetupRequiredError()


class LlmBackedService(BaseService):
    """A service that also needs the model provider."""

    def __init__(self, connection_provider: ConnectionProvider,
                 llm_provider: LlmProvider) -> None:
        super().__init__(connection_provider)
        self._llm_provider = llm_provider

    def llm(self) -> Any:
        try:
            return self._llm_provider()
        except Exception as exc:  # noqa: BLE001
            _log.error("LLM provider unavailable: %s: %s", type(exc).__name__, exc)
            raise DependencyUnavailableError(
                "The model provider is not reachable or no API key is configured."
            ) from exc


def to_bool(value: Any) -> bool:
    """MySQL TINYINT(1) comes back as 0/1; JSON needs a real boolean."""
    return bool(value)


def clean_dict(row: Any) -> dict[str, Any]:
    """DictCursor rows are already dicts; copy so callers can mutate freely."""
    return dict(row) if row else {}
