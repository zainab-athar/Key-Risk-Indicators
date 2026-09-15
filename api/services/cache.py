"""Short-lived store for search results, behind a swappable interface.

WHY THIS EXISTS. A recorded review must carry a snapshot of what the model actually said -
score, band, rank, rationale - because the model is not deterministic and re-running the
search would produce different values. An audit trail that cannot reproduce its own
evidence is worthless.

That leaves two options for the HTTP flow:

  a) the client posts the candidate objects back, which lets a caller forge the snapshot;
  b) the server remembers the shortlist for a short window and the client references it
     by id.

(b) is chosen: the recorded evidence is then always what the server produced.

The in-memory implementation is single-process, so results do not survive a restart and
are not shared across replicas. That is acceptable for a pilot and stated plainly rather
than hidden. `SearchResultStore` is the interface to implement for Redis or a table when
this runs multi-replica.
"""
from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Protocol


class SearchResultStore(Protocol):
    """Strategy interface - swap the backend without touching the services."""

    def put(self, payload: dict[str, Any]) -> tuple[str, float]: ...

    def get(self, search_id: str) -> dict[str, Any] | None: ...

    def size(self) -> int: ...


class InMemorySearchResultStore:
    """TTL + max-entries dict, guarded by a lock (uvicorn serves sync handlers on threads).

    Eviction is oldest-first once `max_entries` is reached, so a burst of searches cannot
    grow the process heap without bound.
    """

    def __init__(self, ttl_seconds: int, max_entries: int) -> None:
        self._ttl = ttl_seconds
        self._max = max_entries
        self._items: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def put(self, payload: dict[str, Any]) -> tuple[str, float]:
        search_id = uuid.uuid4().hex
        expires_at = time.time() + self._ttl
        with self._lock:
            self._purge_expired_locked()
            if len(self._items) >= self._max:
                oldest = min(self._items, key=lambda key: self._items[key][0])
                self._items.pop(oldest, None)
            self._items[search_id] = (expires_at, payload)
        return search_id, expires_at

    def get(self, search_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._purge_expired_locked()
            entry = self._items.get(search_id)
            return entry[1] if entry else None

    def size(self) -> int:
        with self._lock:
            self._purge_expired_locked()
            return len(self._items)

    def _purge_expired_locked(self) -> None:
        now = time.time()
        for key in [k for k, (expires, _) in self._items.items() if expires <= now]:
            self._items.pop(key, None)
