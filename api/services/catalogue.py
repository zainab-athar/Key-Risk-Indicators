"""Read-only services: health, project status, the indicator catalogue, data quality.

Everything here wraps existing stage modules. No ranking or threshold logic is
reimplemented - the API is a transport over the same code the CLI calls.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from api.errors import NotFoundError
from api.services.base import BaseService, LlmBackedService

_log = logging.getLogger("api.services.catalogue")

_PLACEHOLDER_WARNING = (
    "data_owner, data_source and threshold_basis are AI-SUGGESTED placeholders for all 80 "
    "indicators and nobody has confirmed them. Treat them as unverified until the "
    "indicator owner signs them off."
)


class HealthService(BaseService):
    """Readiness of every collaborator, so a deployment can be verified without guessing."""

    def __init__(self, connection_provider: Any, settings: Any, cache: Any) -> None:
        super().__init__(connection_provider)
        self._settings = settings
        self._cache = cache

    def check(self) -> dict[str, Any]:
        checks: list[dict[str, Any]] = []
        library: dict[str, int] = {}

        key_present = bool(self._settings.llm.api_key)
        checks.append({
            "name": "llm_api_key",
            "ok": key_present,
            "detail": (f"configured, model {self._settings.llm.model}" if key_present
                       else "OPENROUTER_API_KEY is not set - search will fail"),
        })

        # Reported, not enforced: /health has to stay reachable by load-balancer probes, so
        # it cannot itself require a key. Surfacing the mode here is how an operator finds
        # out the API is open BEFORE it is exposed, rather than from the audit trail after.
        from api.dependencies import get_authenticator

        auth = get_authenticator()
        checks.append({
            "name": "authentication",
            "ok": auth.enabled,
            "detail": (f"API key required, {auth.principal_count} principal(s) configured"
                       if auth.enabled else
                       "API_KEYS is NOT set - the API is OPEN and decisions will be "
                       "recorded as 'anonymous'. Acceptable for a localhost pilot only."),
        })

        db_ok = False
        try:
            with self.connection() as conn:
                db_ok = True
                cur = conn.cursor()
                for table in ("indicator", "risk", "risk_indicator_map", "threshold_rule"):
                    cur.execute(f"SELECT COUNT(*) AS n FROM `{table}`")
                    library[table] = cur.fetchone()["n"]
                checks.append({"name": "database", "ok": True,
                               "detail": f"connected to {self._settings.db.database}"})

                from stage3_review import store as review_store
                from stage4_thresholds import store as threshold_store

                review_ready = review_store.tables_ready(conn)
                threshold_ready = threshold_store.tables_ready(conn)
                checks.append({
                    "name": "review_tables", "ok": review_ready,
                    "detail": "ready" if review_ready
                    else "missing - run 'python main.py setup'"})
                checks.append({
                    "name": "threshold_tables", "ok": threshold_ready,
                    "detail": "ready" if threshold_ready
                    else "missing - run 'python main.py setup'"})

                if threshold_ready:
                    cur.execute("SELECT COUNT(*) AS n FROM indicator_observation")
                    library["indicator_observation"] = cur.fetchone()["n"]
        except Exception as exc:  # noqa: BLE001 - health must report, never raise
            checks.append({"name": "database", "ok": False,
                           "detail": f"unreachable: {type(exc).__name__}"})

        from stage2_search import dedupe

        verdicts = dedupe.load_scan_verdicts()
        checks.append({
            "name": "duplicate_verdicts",
            "ok": bool(verdicts),
            "detail": (f"{len(verdicts)} adjudicated pair(s) on file" if verdicts
                       else "none on file - overlap warnings fall back to a weaker "
                            "wording check. POST /api/duplicates/scan to build them"),
        })
        checks.append({"name": "search_cache", "ok": True,
                       "detail": f"{self._cache.size()} cached shortlist(s)"})

        if not db_ok:
            status = "unavailable"
        elif all(c["ok"] for c in checks):
            status = "ok"
        else:
            status = "degraded"
        return {"status": status, "version": self._settings.version,
                "model": self._settings.llm.model, "checks": checks, "library": library}


class StatusService:
    """Project/stage progress, read from the tracker rather than hardcoded."""

    def __init__(self, tracker_path: str) -> None:
        self._tracker_path = tracker_path

    def read(self, include_tasks: bool = False) -> dict[str, Any]:
        if not os.path.exists(self._tracker_path):
            raise NotFoundError("steps.json (the project tracker) was not found.")
        with open(self._tracker_path, encoding="utf-8") as handle:
            data = json.load(handle)

        stages: list[dict[str, Any]] = []
        done = total = 0
        for stage in data.get("stages", []):
            counts: dict[str, int] = {}
            for task in stage.get("tasks", []):
                counts[task["status"]] = counts.get(task["status"], 0) + 1
            total += len(stage.get("tasks", []))
            done += counts.get("done", 0)
            stages.append({
                "id": stage["id"], "name": stage["name"], "status": stage["status"],
                "task_counts": counts,
                "tasks": [{"id": t["id"], "description": t["description"],
                           "status": t["status"]} for t in stage.get("tasks", [])]
                if include_tasks else [],
            })
        return {
            "project": data.get("project", ""),
            "core_principle": data.get("core_principle", ""),
            "last_updated": data.get("last_updated", ""),
            "tasks_done": done, "tasks_total": total, "stages": stages,
        }


class IndicatorService(BaseService):
    """The catalogue. `id_type_conflict` is attached everywhere an indicator is returned."""

    def list_indicators(self, indicator_type: str | None = None,
                        department: str | None = None,
                        search: str | None = None) -> list[dict[str, Any]]:
        from core import db as dbmod
        from stage2_search import dq

        with self.connection() as conn:
            rows = dbmod.get_indicator_catalog(conn)

        out: list[dict[str, Any]] = []
        needle = (search or "").strip().lower()
        for row in rows:
            if indicator_type and row["indicator_type"] != indicator_type.upper():
                continue
            if department and department.lower() not in (row.get("departments") or "").lower():
                continue
            if needle and needle not in f"{row['indicator_id']} {row['name']}".lower():
                continue
            out.append({
                "indicator_id": row["indicator_id"],
                "name": row["name"],
                "indicator_type": row["indicator_type"],
                "departments": row.get("departments") or None,
                "unit": row.get("unit"),
                "frequency": row.get("frequency"),
                "id_type_conflict": dq.has_type_conflict(row["indicator_id"],
                                                         row["indicator_type"]),
            })
        return out

    def get_indicator(self, indicator_id: str) -> dict[str, Any]:
        from core import db as dbmod
        from stage2_search import dq

        with self.connection() as conn:
            row = dbmod.get_indicator_full(conn, indicator_id)
        if row is None:
            raise NotFoundError(f"Indicator {indicator_id} does not exist.")

        detail = dict(row)
        detail["departments"] = "; ".join(row.get("departments") or [])
        detail["id_type_conflict"] = dq.has_type_conflict(row["indicator_id"],
                                                          row["indicator_type"])
        for flag in ("data_source_confirmed", "data_owner_confirmed",
                     "threshold_basis_confirmed"):
            detail[flag] = bool(row.get(flag))
        if not all(detail[f] for f in ("data_source_confirmed", "data_owner_confirmed",
                                       "threshold_basis_confirmed")):
            detail["unconfirmed_placeholder_warning"] = _PLACEHOLDER_WARNING
        return detail


class DataQualityService(BaseService):
    """The id/type conflict report - the same rule the ranker applies."""

    def id_type_conflicts(self) -> dict[str, Any]:
        from core import db as dbmod
        from stage2_search import dq

        with self.connection() as conn:
            total = len(dbmod.get_indicator_catalog(conn))
            conflicts = dq.find_type_conflicts(conn)

        stats = dq.summarise(conflicts, total)
        return {
            "indicators_checked": stats["indicators_total"],
            "conflicts": stats["conflicts"],
            "clean": stats["clean"],
            "breakdown": stats["breakdown"],
            "rule": dq.TYPE_AUTHORITY_NOTE,
            "ids_renamed": False,
            "items": conflicts,
        }


class DuplicateService(LlmBackedService):
    """Near-duplicate detection. Reading verdicts is cheap; scanning costs model calls."""

    def stored_verdicts(self) -> dict[str, Any]:
        from stage2_search import dedupe

        verdicts = dedupe.load_scan_verdicts()
        pairs = [
            {"verdict": v["verdict"], "similarity": 0.0,
             "indicator_a": a, "name_a": "", "indicator_b": b, "name_b": "",
             "keep": v.get("keep") or None, "reason": v.get("reason") or None}
            for (a, b), v in sorted(verdicts.items())
        ]
        tally: dict[str, int] = {}
        for pair in pairs:
            tally[pair["verdict"]] = tally.get(pair["verdict"], 0) + 1
        return {"indicators": 0, "pairs_possible": 0, "pairs_nominated": len(pairs),
                "threshold": 0.0, "adjudicated": bool(pairs), "verdicts": tally,
                "distribution": {}, "pairs_dropped_by_cap": 0, "pairs": pairs}

    def scan(self, threshold: float | None = None, use_llm: bool = True) -> dict[str, Any]:
        from stage2_search import dedupe

        with self.connection() as conn:
            rows, stats = dedupe.scan(conn=conn, threshold=threshold, use_llm=use_llm,
                                      llm=self.llm() if use_llm else None)
            if use_llm:
                dedupe.write_csv(rows, dedupe.OUT_CSV)
            else:
                dedupe.write_csv(rows, dedupe.NOMINEES_CSV)

        return {
            "indicators": stats["indicators"],
            "pairs_possible": stats["pairs_possible"],
            "pairs_nominated": stats["pairs_nominated"],
            "threshold": stats["threshold"],
            "adjudicated": stats["adjudicated"],
            "verdicts": stats["verdicts"],
            "distribution": stats.get("distribution") or {},
            "pairs_dropped_by_cap": stats.get("pairs_dropped_by_cap", 0),
            "pairs": [
                {"verdict": r.get("verdict") or "NOMINATED",
                 "similarity": float(r["similarity"]),
                 "indicator_a": r["indicator_a"], "name_a": r["name_a"],
                 "type_a": r.get("type_a"),
                 "indicator_b": r["indicator_b"], "name_b": r["name_b"],
                 "type_b": r.get("type_b"),
                 "keep": r.get("keep") or None, "reason": r.get("reason") or None,
                 "shared_terms": r.get("shared_terms")}
                for r in rows
            ],
        }
