"""Stage 2 over HTTP: rank the catalogue, band the result, cache it for the review step."""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from api.services.base import LlmBackedService
from api.services.cache import SearchResultStore

_log = logging.getLogger("api.services.search")


class SearchService(LlmBackedService):
    """Wraps stage2_search.search.recommend_indicators.

    The ranking, the quality bar and the overlap check are untouched - this only shapes the
    result for JSON and stores it so POST /api/reviews can reference the exact shortlist.
    """

    def __init__(self, connection_provider: Any, llm_provider: Any,
                 cache: SearchResultStore) -> None:
        super().__init__(connection_provider, llm_provider)
        self._cache = cache

    def search(self, risk: str, top_k: int) -> dict[str, Any]:
        from stage2_search.search import recommend_indicators

        # ONE client for the whole request. This used to call self._llm_provider() again
        # further down just to read the model name, constructing a second and third provider
        # per search - and reaching past the interface into `.s.model` to do it, so a
        # provider without that private attribute silently recorded the model as "unknown"
        # in the audit snapshot. LLMClient exposes `model`; that is what the snapshot uses.
        client = self.llm()
        with self.connection() as conn:
            result = recommend_indicators(risk, top_k=top_k, llm=client, conn=conn)

        recommended = [self._candidate(c, "recommended", i)
                       for i, c in enumerate(result["candidates"], 1)]
        held_back = [self._candidate(c, "weak", i)
                     for i, c in enumerate(result["weak_candidates"], 1)]

        # cached so the recorded decision carries the model's ACTUAL scores and wording;
        # model_raw is dropped - it is large and adds nothing a caller can use
        payload = {
            "risk_input": risk,
            "resolved_as": result["resolved_as"],
            "risk_id": result["risk_id"],
            "no_good_match": result["no_good_match"],
            "agent_note": result.get("note"),
            "quality_bar": result["quality_bar"],
            "candidates": {c["indicator_id"]: c for c in recommended + held_back},
            "model": client.model,
        }
        search_id, expires_at = self._cache.put(payload)

        return {
            "search_id": search_id,
            "resolved_as": result["resolved_as"],
            "risk_id": result["risk_id"],
            "risk_input": risk,
            "no_good_match": result["no_good_match"],
            "no_good_match_reason": result.get("no_good_match_reason"),
            "propose_new": result.get("propose_new", False),
            "agent_note": result.get("note"),
            "quality_bar": result["quality_bar"],
            "recommended": recommended,
            "held_back": held_back,
            "overlaps": [self._overlap(o) for o in result.get("overlaps") or []],
            "hallucinated_ids_dropped": result.get("hallucinated_ids_dropped") or [],
            "model": payload["model"],
            "expires_at": dt.datetime.fromtimestamp(expires_at),
        }

    def cached(self, search_id: str) -> dict[str, Any] | None:
        return self._cache.get(search_id)

    @staticmethod
    def _candidate(candidate: dict[str, Any], band: str, rank: int) -> dict[str, Any]:
        return {
            "indicator_id": candidate["indicator_id"],
            "type": candidate["type"],
            "name": candidate["name"],
            "departments": candidate.get("departments"),
            "score": candidate.get("score"),
            "rationale": candidate.get("rationale"),
            "early_warning": candidate.get("early_warning"),
            "already_linked": bool(candidate.get("already_linked")),
            "id_prefix_conflict": bool(candidate.get("id_prefix_conflict")),
            "band": band,
            "rank": rank,
            "band_reason": candidate.get("band_reason"),
        }

    @staticmethod
    def _overlap(overlap: dict[str, Any]) -> dict[str, Any]:
        return {
            "indicator_a": overlap["indicator_a"],
            "indicator_b": overlap["indicator_b"],
            "verdict": overlap.get("verdict", "SUSPECTED"),
            "similarity": float(overlap.get("similarity") or 0.0),
            "name_a": overlap.get("name_a", ""),
            "name_b": overlap.get("name_b", ""),
            "note": overlap.get("note", ""),
            "reason": overlap.get("reason") or None,
            "source": overlap.get("source"),
        }
