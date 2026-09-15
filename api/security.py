"""Authentication and rate limiting for the REST API.

TWO PROBLEMS THIS SOLVES.

  IDENTITY. The service layer is careful that a caller cannot forge the MODEL's score - the
  snapshot is read from the server-side cache, not the request body. But the HUMAN's
  identity was self-asserted: `reviewer` and `chosen_by` were free text in the body, so
  anyone who could reach the port could record governance decisions under any name. That
  undermines the audit trail the whole system exists to produce. The reviewer is now
  DERIVED FROM THE AUTHENTICATED PRINCIPAL and the body value is ignored.

  COST. `POST /api/search` makes one model call and `POST /api/duplicates/scan` makes
  roughly a dozen. Unauthenticated and unthrottled, that is a way to burn the provider
  quota, not merely an audit gap. The model-backed routes carry a per-principal rate limit.

CONFIGURATION. `API_KEYS` holds comma-separated entries, each either `key` or
`key:principal`:

    API_KEYS=k-abc123:a.khan,k-def456:z.athar

If `API_KEYS` is UNSET the API runs OPEN and every response is attributed to
`anonymous`, with a loud warning at startup and on each write. That is deliberate so a
localhost pilot needs no setup - but it must not be how this is deployed anywhere shared.
`main.py doctor` reports which mode is active.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import APIKeyHeader

from api.errors import ApiError, ValidationError

_log = logging.getLogger("api.security")

API_KEY_HEADER = "X-API-Key"
ANONYMOUS = "anonymous"

_header_scheme = APIKeyHeader(name=API_KEY_HEADER, auto_error=False)


class UnauthorisedError(ApiError):
    status_code = 401
    code = "unauthorised"
    public_message = f"A valid {API_KEY_HEADER} header is required for this endpoint."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message, headers={"WWW-Authenticate": API_KEY_HEADER})


class RateLimitedError(ApiError):
    status_code = 429
    code = "rate_limited"
    public_message = "Too many requests. Slow down and retry shortly."


@dataclass(frozen=True)
class Principal:
    """Who is calling. `name` is what gets written into the audit trail."""

    name: str
    authenticated: bool

    @property
    def is_anonymous(self) -> bool:
        return not self.authenticated


def _load_keys() -> dict[str, str]:
    """key -> principal name. Empty dict means the API is running open."""
    raw = os.environ.get("API_KEYS", "").strip()
    if not raw:
        return {}
    keys: dict[str, str] = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        key, _, name = entry.partition(":")
        key = key.strip()
        if key:
            keys[key] = (name.strip() or key[:8])
    return keys


class Authenticator:
    """Resolves a request to a Principal. Constructed once in api/dependencies.py."""

    def __init__(self, keys: dict[str, str] | None = None) -> None:
        self._keys = keys if keys is not None else _load_keys()
        if not self._keys:
            _log.warning(
                "API_KEYS is not set - the API is running OPEN and every action will be "
                "attributed to '%s'. Acceptable for a localhost pilot ONLY; set API_KEYS "
                "before any shared or networked deployment.", ANONYMOUS)
        else:
            _log.info("API key authentication enabled for %d principal(s)", len(self._keys))

    @property
    def enabled(self) -> bool:
        return bool(self._keys)

    @property
    def principal_count(self) -> int:
        return len(self._keys)

    def resolve(self, presented: str | None) -> Principal:
        if not self._keys:
            return Principal(ANONYMOUS, authenticated=False)
        if not presented:
            raise UnauthorisedError()
        name = self._keys.get(presented.strip())
        if name is None:
            _log.warning("rejected an unrecognised %s", API_KEY_HEADER)
            raise UnauthorisedError()
        return Principal(name, authenticated=True)


class RateLimiter:
    """Fixed-window counter per principal per bucket. In-memory, single process.

    Deliberately simple: it exists to stop a runaway or hostile caller draining the model
    quota, not to be a fair scheduler. Like the search cache, it does not span workers -
    documented rather than pretended otherwise.
    """

    def __init__(self, limit: int, window_seconds: int) -> None:
        self._limit = limit
        self._window = window_seconds
        self._hits: dict[tuple[str, str], list[float]] = {}
        self._lock = threading.Lock()

    def check(self, principal: str, bucket: str) -> None:
        if self._limit <= 0:
            return
        now = time.time()
        key = (principal, bucket)
        with self._lock:
            recent = [t for t in self._hits.get(key, []) if now - t < self._window]
            if len(recent) >= self._limit:
                oldest = min(recent)
                retry_in = int(self._window - (now - oldest)) + 1
                raise RateLimitedError(
                    f"Limit is {self._limit} request(s) per {self._window}s for "
                    f"'{bucket}'. Retry in about {retry_in}s.",
                    headers={"Retry-After": str(retry_in)})
            recent.append(now)
            self._hits[key] = recent


# --- FastAPI dependencies -------------------------------------------------------------
def current_principal(
    request: Request,
    presented: Annotated[str | None, Depends(_header_scheme)] = None,
) -> Principal:
    """Auth dependency for every route. Attaches the principal to request.state too, so
    the error handler can log who a failing call belonged to."""
    from api.dependencies import get_authenticator

    principal = get_authenticator().resolve(presented)
    request.state.principal = principal
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def model_call_guard(bucket: str):
    """Rate-limit dependency for the model-backed routes."""

    def _guard(principal: CurrentPrincipal) -> Principal:
        from api.dependencies import get_rate_limiter

        get_rate_limiter().check(principal.name, bucket)
        return principal

    return _guard


def attribute(principal: Principal, submitted: str | None, field: str) -> str:
    """The name to record. The authenticated principal WINS over the request body.

    When running open there is nobody to derive from, so a submitted name is accepted and
    tagged as unverified - it must never be mistaken for an authenticated identity.
    """
    if principal.authenticated:
        if submitted and submitted.strip() and submitted.strip() != principal.name:
            _log.info("ignoring submitted %s=%r; recording authenticated principal %r",
                      field, submitted, principal.name)
        return principal.name
    if submitted and submitted.strip():
        return f"{submitted.strip()} (unverified)"
    raise ValidationError(
        f"`{field}` is required when the API is running without authentication "
        f"(API_KEYS is not set, so there is no principal to derive it from).")
