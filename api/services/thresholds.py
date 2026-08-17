"""Stage 4 over HTTP: list threshold options, choose one, prove the arithmetic.

The governance separation is preserved exactly: the AI names a METHOD, the deterministic
engine computes every number, and the human picks. This service adds no numbers of its own.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from api.errors import ConflictError, NotFoundError, ValidationError
from api.services.base import LlmBackedService

_log = logging.getLogger("api.services.thresholds")


class ThresholdService(LlmBackedService):
    """Wraps stage4_thresholds.options / calculator / validate / store."""

    def options(self, indicator_id: str) -> dict[str, Any]:
        from core import db as dbmod
        from stage4_thresholds import options as options_mod

        with self.connection() as conn:
            self.require_threshold_tables(conn)
            indicator = dbmod.get_indicator_full(conn, indicator_id)
            if indicator is None:
                raise NotFoundError(f"Indicator {indicator_id} does not exist.")
            observations = dbmod.get_observations(conn, indicator_id)
            options, context = options_mod.build_options(
                conn, indicator, observations, llm=self.llm())

        advice = context.get("ai_advice") or {}
        return {
            "indicator_id": indicator_id,
            "name": indicator["name"],
            "route": context["route"],
            "direction": context["direction"],
            "binding_source": context.get("binding_source"),
            "binding_note": context.get("binding_note"),
            "zero_tolerance": bool(context.get("zero_tolerance")),
            "zero_tolerance_evidence": context.get("zero_tolerance_evidence"),
            "zero_tolerance_scope": context.get("zero_tolerance_scope") or [],
            "observations": context["observations"],
            "ai_method": advice.get("method_code"),
            "ai_rationale": advice.get("rationale"),
            "ai_concerns": advice.get("concerns"),
            "options": [self._option(o) for o in options],
            "unavailable_methods": context.get("shortfall") or [],
        }

    def choose(self, request: Any) -> dict[str, Any]:
        """Record the reviewer's chosen threshold, validated exactly as the CLI does."""
        from core import db as dbmod
        from stage4_thresholds import choose as choose_mod
        from stage4_thresholds import options as options_mod
        from stage4_thresholds import store as threshold_store
        from stage4_thresholds import validate

        with self.connection() as conn:
            self.require_threshold_tables(conn)
            indicator = dbmod.get_indicator_full(conn, request.indicator_id)
            if indicator is None:
                raise NotFoundError(f"Indicator {request.indicator_id} does not exist.")
            observations = dbmod.get_observations(conn, request.indicator_id)
            options, context = options_mod.build_options(
                conn, indicator, observations, llm=self.llm())

            by_key = {o["key"]: o for o in options}
            picked = by_key.get(request.option_key)
            if picked is None:
                raise ValidationError(
                    f"option_key {request.option_key!r} is not offered for this indicator.",
                    details={"available": sorted(by_key)})

            conditions = picked["conditions"]
            trace = picked["trace"]
            reason = (request.reason or "").strip() or None

            if picked["method_code"] == "manual_entry":
                if request.manual is None:
                    raise ValidationError(
                        "This option needs `manual.green_edge` and `manual.red_edge`.")
                if not reason:
                    raise ValidationError(
                        "A hand-entered threshold requires `reason`.")
                unit = self._unit_for(indicator)
                conditions = options_mod.manual_conditions(
                    request.manual.green_edge, request.manual.red_edge,
                    context["direction"], unit, indicator.get("name"), request.chosen_by)
                trace = (f"ENTERED BY HAND by {request.chosen_by} via the API - not "
                         f"computed.\n  green edge = {request.manual.green_edge}  "
                         f"red edge = {request.manual.red_edge}  unit = {unit}\n"
                         f"  direction = {context['direction']}\n"
                         "  No statistical basis: a starting point so measurement can "
                         "begin. Re-base once enough history is recorded.")
            elif not picked["recommended"] and not reason:
                raise ValidationError(
                    "`reason` is required when choosing an option other than the "
                    "recommended one.")

            shell = {
                "route": (picked["route"] if picked["route"] != "manual"
                          else context["route"]),
                "method_code": picked["method_code"],
                "direction": context["direction"],
                "zero_tolerance": 1 if context["zero_tolerance"] else 0,
                "zero_tolerance_evidence": context.get("zero_tolerance_evidence"),
                "zero_tolerance_scope": context.get("zero_tolerance_scope") or [],
                "data_points_used": (context["observations"]
                                     if picked["route"] == "statistical" else None),
            }
            status, findings = validate.check(shell, conditions, indicator)

            frequency = request.record_frequency
            due = None
            if status != "failed":
                frequency = frequency or choose_mod.suggest_frequency(indicator)
                due = choose_mod.next_due_date(frequency)
            else:
                frequency = None

            proposal = {
                "indicator_id": request.indicator_id,
                "risk_id": request.risk_id,
                "source_session_id": None,
                "route": shell["route"] if status != "failed" else "blocked",
                "binding_source": context.get("binding_source"),
                "method_code": picked["method_code"],
                "method_source": picked["method_source"],
                "ai_rationale": self._ai_note(context),
                "direction": context["direction"],
                "data_points_used": shell["data_points_used"],
                "data_window": None,
                "calc_trace": trace,
                "zero_tolerance": shell["zero_tolerance"],
                "zero_tolerance_evidence": shell["zero_tolerance_evidence"],
                "validation_status": status,
                "validation_notes": validate.format_findings(findings, indent=""),
                "status": "blocked" if status == "failed" else "proposed",
                "blocked_reason": ("Failed validation at selection time."
                                   if status == "failed" else None),
                "conditions": conditions,
                "created_by": request.chosen_by,
                "chosen": 0 if status == "failed" else 1,
                "chosen_at": dt.datetime.now(),
                "chosen_by": request.chosen_by,
                "chosen_reason": reason,
                "record_frequency": frequency,
                "next_due": due,
            }
            # supersede + insert in ONE transaction, and retry on an id collision - both
            # matter more here than in the CLI, because the API is concurrent
            if proposal["chosen"]:
                proposal_id = threshold_store.save_chosen_proposal(conn, proposal)
            else:
                proposal_id = threshold_store.save_proposal(conn, proposal)

            # PARITY WITH THE CLI: record the options that were derived but not taken, so
            # "we considered a 12-period mean and rejected it" is answerable for a decision
            # made over HTTP too. Without this the API left a weaker audit trail than the
            # terminal for the very same decision.
            alternatives = threshold_store.save_alternatives(
                conn, proposal, options, picked, created_by=request.chosen_by)

            saved = threshold_store.get_proposals(conn, indicator_id=request.indicator_id)
            record = next((p for p in saved if p["proposal_id"] == proposal_id), None)
            if record is not None:
                record["alternatives_recorded"] = alternatives

        if record is None:  # pragma: no cover - the insert would have raised
            raise ConflictError("The proposal was saved but could not be read back.")
        return self._threshold(record)

    def list_thresholds(self, chosen_only: bool = True,
                        indicator_id: str | None = None) -> list[dict[str, Any]]:
        from stage4_thresholds import store as threshold_store

        with self.connection() as conn:
            self.require_threshold_tables(conn)
            rows = (threshold_store.get_chosen(conn, indicator_id) if chosen_only
                    else threshold_store.get_proposals(conn, indicator_id=indicator_id))
        return [self._threshold(r) for r in rows]

    def calculate(self, method_code: str, values: list[float], direction: str,
                  unit: str, metric_label: str) -> dict[str, Any]:
        """The deterministic calculator on a supplied series. Stores nothing."""
        from stage4_thresholds import calculator

        observations = [{"value": v, "period_end": None, "is_estimate": False}
                        for v in values]
        try:
            conditions, trace = calculator.calculate(
                method_code, observations, direction, unit=unit, metric_label=metric_label)
        except calculator.InsufficientData as exc:
            raise ValidationError(str(exc), details={
                "method_code": method_code, "supplied": len(values),
                "needed": exc.needed}) from exc
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

        return {"method_code": method_code, "direction": direction,
                "observations_used": len(values),
                "conditions": [self._condition(c) for c in conditions],
                "derivation": trace}

    # ---------------------------------------------------------------- mapping
    @staticmethod
    def _unit_for(indicator: dict[str, Any]) -> str:
        return ("percent" if (indicator.get("unit") or "").lower() == "percentage"
                else "count")

    @staticmethod
    def _ai_note(context: dict[str, Any]) -> str | None:
        advice = context.get("ai_advice") or {}
        parts = [advice.get("rationale"), advice.get("concerns")]
        return "  ".join(p for p in parts if p) or None

    @classmethod
    def _option(cls, option: dict[str, Any]) -> dict[str, Any]:
        status, findings = option["validation"]
        return {
            "key": option["key"], "label": option["label"],
            "method_code": option["method_code"], "route": option["route"],
            "method_source": option["method_source"],
            "recommended": option["recommended"], "ai_pick": option["ai_pick"],
            "needs_reason": option["needs_reason"],
            "conditions": [cls._condition(c) for c in option["conditions"]],
            "trace": option["trace"],
            "validation_status": status,
            "validation_findings": [{"severity": sev, "message": msg}
                                    for sev, msg in findings],
        }

    @staticmethod
    def _condition(condition: dict[str, Any]) -> dict[str, Any]:
        return {
            "band": condition["band"],
            "condition_seq": condition.get("condition_seq") or 1,
            "metric_label": condition.get("metric_label"),
            "operator": condition.get("operator"),
            "value_low": condition.get("value_low"),
            "value_high": condition.get("value_high"),
            "unit": condition.get("unit"),
            "join_to_next": condition.get("join_to_next"),
            "qualitative_note": condition.get("qualitative_note"),
            "needs_human": bool(condition.get("needs_human")),
        }

    @classmethod
    def _threshold(cls, record: dict[str, Any]) -> dict[str, Any]:
        out = dict(record)
        out["zero_tolerance"] = bool(record.get("zero_tolerance"))
        out["chosen"] = bool(record.get("chosen"))
        out["conditions"] = [cls._condition(c) for c in record.get("conditions") or []]
        return out
