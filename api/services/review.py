"""Stage 3 over HTTP: record a reviewer's decisions against a cached shortlist."""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from api.errors import NotFoundError, ValidationError
from api.services.base import BaseService
from api.services.cache import SearchResultStore

_log = logging.getLogger("api.services.review")


class ReviewService(BaseService):
    """Wraps stage3_review.store.

    Two rules carried over from the interactive session, because they are governance
    controls rather than UI conveniences:

      * accepting a HELD-BACK candidate is an override and REQUIRES a written reason;
      * every decision stores a snapshot of what the model said at decision time, taken
        from the cached shortlist rather than from the request body, so a caller cannot
        submit a flattering score alongside their decision.
    """

    def __init__(self, connection_provider: Any, cache: SearchResultStore) -> None:
        super().__init__(connection_provider)
        self._cache = cache

    def record(self, search_id: str, reviewer: str,
               decisions: list[Any]) -> dict[str, Any]:
        from stage3_review import store as review_store

        cached = self._cache.get(search_id)
        if cached is None:
            raise NotFoundError(
                "That search_id is unknown or has expired. Run POST /api/search again and "
                "use the new search_id. Shortlists are held briefly so the recorded "
                "decision carries the exact scores the model produced.")

        candidates: dict[str, Any] = cached["candidates"]
        unknown = [d.indicator_id for d in decisions if d.indicator_id not in candidates]
        if unknown:
            raise ValidationError(
                "These indicators were not in that shortlist, so there is no AI snapshot "
                "to record against them.", details={"unknown_indicators": unknown,
                                                    "shortlist": sorted(candidates)})

        missing_reason = [
            d.indicator_id for d in decisions
            if d.decision == "accepted"
            and candidates[d.indicator_id]["band"] == "weak"
            and not (d.note or "").strip()
        ]
        if missing_reason:
            raise ValidationError(
                "Accepting a held-back candidate overrides the quality bar and requires a "
                "reason in `note`.", details={"needs_reason": missing_reason})

        now = dt.datetime.now()
        rows = []
        for decision in decisions:
            snapshot = candidates[decision.indicator_id]
            rows.append({
                "indicator_id": decision.indicator_id,
                "decision": decision.decision,
                "reviewer_note": decision.note,
                "decided_at": now,
                "band": snapshot["band"],
                "rank_shown": snapshot["rank"],
                "ai_score": snapshot.get("score"),
                "ai_rationale": snapshot.get("rationale"),
                "early_warning": (1 if snapshot.get("early_warning") else 0),
                "already_linked": (1 if snapshot.get("already_linked") else 0),
                "id_type_conflict": (1 if snapshot.get("id_prefix_conflict") else 0),
            })

        with self.connection() as conn:
            self.require_review_tables(conn)
            session_id = review_store.next_session_id(conn, now)
            bar = cached["quality_bar"]
            review_store.save_session(conn, {
                "session_id": session_id,
                "created_at": now,
                "reviewer": reviewer,
                "risk_input": cached["risk_input"],
                "input_type": cached["resolved_as"],
                "risk_id": cached["risk_id"],
                "model": cached.get("model"),
                "min_score": bar["min_score"],
                "relative_drop": bar["relative_drop"],
                "candidates_shown": len(candidates),
                "no_good_match": 1 if cached["no_good_match"] else 0,
                "agent_note": cached.get("agent_note"),
                "status": "completed",
            })
            review_store.save_decisions(conn, session_id, rows)
            counts = review_store.session_summary(conn, session_id)

        accepted = [r["indicator_id"] for r in rows if r["decision"] == "accepted"]
        return {
            "session_id": session_id,
            "reviewer": reviewer,
            "risk_input": cached["risk_input"],
            "risk_id": cached["risk_id"],
            "counts": counts,
            "queued_for_thresholds": accepted,
        }

    def decision_log(self, limit: int | None = None) -> list[dict[str, Any]]:
        from stage3_review import store as review_store

        with self.connection() as conn:
            self.require_review_tables(conn)
            return [dict(r) for r in review_store.decision_log(conn, limit=limit)]

    def accepted(self, risk_id: str | None = None) -> list[dict[str, Any]]:
        """The threshold queue. `has_threshold` tells a client what still needs deciding."""
        from stage3_review import store as review_store
        from stage4_thresholds import store as threshold_store

        with self.connection() as conn:
            self.require_review_tables(conn)
            rows = review_store.accepted_for_thresholds(conn, risk_id=risk_id)
            chosen = (threshold_store.chosen_indicators(conn)
                      if threshold_store.tables_ready(conn) else set())

        out = []
        for row in rows:
            item = dict(row)
            item["has_threshold"] = item["indicator_id"] in chosen
            out.append(item)
        return out
