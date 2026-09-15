"""Stage 6 over HTTP: record measured values and return the tracking table."""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from api.errors import ConflictError, NotFoundError, ValidationError
from api.services.base import BaseService

_log = logging.getLogger("api.services.tracking")


class TrackingService(BaseService):
    """Wraps stage6_tracking.store and evaluate.

    Recording is restricted to indicators that have a CHOSEN threshold - a value with
    nothing to compare it against is not worth capturing, and would sit in the baseline
    influencing a future re-base with no band to validate it.
    """

    def record(self, indicator_id: str, value: Any, period_end: dt.date | None,
               unit: str | None, source: str | None,
               is_estimate: bool) -> dict[str, Any]:
        from stage4_thresholds import store as threshold_store
        from stage4_thresholds.choose import FREQ_DAYS, next_due_date
        from stage6_tracking import evaluate, store as tracking_store

        with self.connection() as conn:
            self.require_threshold_tables(conn)
            chosen = threshold_store.get_chosen(conn, indicator_id)
            if not chosen:
                raise ConflictError(
                    f"{indicator_id} has no chosen threshold, so a recorded value would "
                    f"have nothing to be evaluated against. Choose one via "
                    f"POST /api/thresholds first.")
            proposal = chosen[0]
            resolved_unit = unit or self._unit_for(proposal)
            period = period_end or dt.date.today()

            # a value its own unit makes impossible is a 422, not a 500 - the caller can fix
            # it, and the message says how
            problem = tracking_store.check_value(value, resolved_unit)
            if problem:
                raise ValidationError(
                    f"{indicator_id}: {problem}. The threshold for this indicator is "
                    f"expressed in '{resolved_unit}'.")
            tracking_store.record_value(conn, indicator_id, period, value, resolved_unit,
                                        source=source, is_estimate=is_estimate)

            band, why = evaluate.evaluate(proposal["conditions"], value,
                                          unit=resolved_unit)
            total = tracking_store.observation_count(conn, indicator_id)

            next_due = proposal.get("next_due")
            frequency = proposal.get("record_frequency")
            if frequency and FREQ_DAYS.get(frequency):
                next_due = next_due_date(frequency, period)
                threshold_store.set_next_due(conn, proposal["proposal_id"], next_due)

        return {"indicator_id": indicator_id, "period_end": period, "value": value,
                "unit": resolved_unit, "band": band, "explanation": why,
                "next_due": next_due, "observations_recorded": total}

    def history(self, indicator_id: str, limit: int = 24) -> list[dict[str, Any]]:
        from stage4_thresholds import store as threshold_store
        from stage6_tracking import evaluate, store as tracking_store

        with self.connection() as conn:
            self.require_threshold_tables(conn)
            rows = tracking_store.history(conn, indicator_id, limit=limit)
            if not rows:
                raise NotFoundError(f"No observations recorded for {indicator_id}.")
            chosen = threshold_store.get_chosen(conn, indicator_id)
            conditions = chosen[0]["conditions"] if chosen else []
            unit = self._unit_for(chosen[0]) if chosen else None

        out = []
        for row in rows:
            band, _ = evaluate.evaluate(conditions, row["value"], unit=unit)
            item = dict(row)
            item["is_estimate"] = bool(row.get("is_estimate"))
            item["band"] = band if conditions else None
            out.append(item)
        return out

    def tracking_table(self) -> dict[str, Any]:
        from stage4_thresholds import store as threshold_store
        from stage6_tracking import evaluate, store as tracking_store

        with self.connection() as conn:
            self.require_threshold_tables(conn)
            chosen = threshold_store.get_chosen(conn)
            rows = []
            for proposal in chosen:
                indicator_id = proposal["indicator_id"]
                latest = tracking_store.latest(conn, indicator_id)
                count = tracking_store.observation_count(conn, indicator_id)
                unit = self._unit_for(proposal)
                band, why = evaluate.evaluate(
                    proposal["conditions"],
                    latest["value"] if latest else None, unit=unit)
                rows.append({
                    "risk_id": proposal.get("risk_id"),
                    "indicator_id": indicator_id,
                    "name": proposal["name"],
                    "proposal_id": proposal["proposal_id"],
                    "route": proposal["route"],
                    "method_code": proposal["method_code"],
                    "direction": proposal["direction"],
                    "record_frequency": proposal.get("record_frequency"),
                    "next_due": proposal.get("next_due"),
                    "chosen_at": proposal.get("chosen_at"),
                    "chosen_by": proposal.get("chosen_by"),
                    "conditions": [self._condition(c) for c in proposal["conditions"]],
                    "latest_value": latest["value"] if latest else None,
                    "latest_period": latest["period_end"] if latest else None,
                    "band": band,
                    "explanation": why,
                    "observations_recorded": count,
                    "rebase_note": self._rebase_note(proposal, count),
                })

        # worst first, so a client rendering this shows problems at the top by default
        order = {"red": 0, "amber": 1, "green": 2, "UNKNOWN": 3}
        rows.sort(key=lambda r: (order.get(r["band"], 9), r["indicator_id"]))
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["band"]] = counts.get(row["band"], 0) + 1
        return {"tracked": len(rows), "counts": counts, "indicators": rows}

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _unit_for(proposal: dict[str, Any]) -> str:
        return ("percent"
                if (proposal.get("indicator_unit") or "").lower() == "percentage"
                else "count")

    @staticmethod
    def _rebase_note(proposal: dict[str, Any], count: int) -> str | None:
        if proposal["method_code"] == "manual_entry":
            if count < 3:
                return (f"{max(0, 3 - count)} more observation(s) before a 3-period mean "
                        f"can replace this hand-entered threshold")
            return "enough history to re-base on a 3-period mean now"
        if proposal["route"] == "statistical":
            return "statistical threshold in use"
        return None  # mandated / zero-tolerance thresholds are not re-based

    @staticmethod
    def _condition(condition: dict[str, Any]) -> dict[str, Any]:
        out = dict(condition)
        out["needs_human"] = bool(condition.get("needs_human"))
        out["condition_seq"] = condition.get("condition_seq") or 1
        return out
