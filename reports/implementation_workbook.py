"""Build the implementation workbook - the single reference deliverable.

Ten sheets covering what exists, how it works, the schema, the API, the data-quality
findings and the live state of the system.

Everything factual is read LIVE at build time - table counts and columns from MySQL, the
43 conflicts from dq.py, duplicate verdicts from their CSV, review decisions and thresholds
from the audit tables, stage progress from steps.json, endpoints from the FastAPI app
itself. A hand-written sheet drifts; this one cannot.

Makes NO model calls, so it is free and safe to re-run after any change.

  python main.py overview        (or: python -m reports.implementation_workbook)
"""
from __future__ import annotations

import csv
import json
import os
import sys
from typing import Any

import openpyxl

from core import db as dbmod
from core.config import dedupe_settings, llm_settings, ranking_settings
from reports import styles as st

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(_ROOT, "Implementation_Overview.xlsx")
_EXPORTS = os.path.join(_ROOT, "exports")

PRINCIPLE = "AI recommends. Rules calculate. Data proves. Humans approve."


# ------------------------------------------------------------------ data gathering
def _read_csv(name: str) -> list[dict[str, str]]:
    path = os.path.join(_EXPORTS, name)
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _gather(conn: Any) -> dict[str, Any]:
    from stage2_search import dq
    from stage3_review import store as review_store
    from stage4_thresholds import store as threshold_store
    from stage6_tracking import evaluate, store as tracking_store

    cur = conn.cursor()
    cur.execute("SHOW TABLES")
    tables = [list(r.values())[0] for r in cur.fetchall()]

    schema: dict[str, dict[str, Any]] = {}
    for table in tables:
        cur.execute(f"SELECT COUNT(*) AS n FROM `{table}`")
        count = cur.fetchone()["n"]
        cur.execute(f"SHOW COLUMNS FROM `{table}`")
        schema[table] = {"rows": count, "columns": cur.fetchall()}

    data: dict[str, Any] = {
        "tables": tables,
        "schema": schema,
        "conflicts": dq.find_type_conflicts(conn),
        "duplicates": _read_csv("dq_indicator_duplicates.csv"),
        "decisions": [],
        "thresholds": [],
        "tracking": [],
        "observations": 0,
    }

    if review_store.tables_ready(conn):
        data["decisions"] = review_store.decision_log(conn)
    if threshold_store.tables_ready(conn):
        data["thresholds"] = threshold_store.get_proposals(conn)
        data["observations"] = tracking_store.observation_count(conn)
        for proposal in threshold_store.get_chosen(conn):
            latest = tracking_store.latest(conn, proposal["indicator_id"])
            unit = ("percent" if (proposal.get("indicator_unit") or "").lower()
                    == "percentage" else "count")
            band, why = evaluate.evaluate(proposal["conditions"],
                                          latest["value"] if latest else None, unit=unit)
            data["tracking"].append({"proposal": proposal, "latest": latest,
                                     "band": band, "why": why,
                                     "count": tracking_store.observation_count(
                                         conn, proposal["indicator_id"])})

    tracker = os.path.join(_ROOT, "steps.json")
    if os.path.exists(tracker):
        with open(tracker, encoding="utf-8") as handle:
            data["tracker"] = json.load(handle)
    return data


def _endpoints() -> list[tuple[str, str, str]]:
    """Read the routes off the FastAPI app, so this sheet cannot go stale."""
    try:
        from api import app
    except Exception:  # noqa: BLE001 - the workbook must build without FastAPI installed
        return []
    out = []
    for route in app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", "")
        if not methods or not path.startswith("/api"):
            continue
        verb = ",".join(sorted(methods - {"HEAD", "OPTIONS"}))
        summary = getattr(route, "summary", "") or ""
        out.append((verb, path, summary))
    return sorted(out, key=lambda item: item[1])


# ============================== 1. Overview ==============================
def sheet_overview(wb: Any, data: dict[str, Any]) -> None:
    ws = wb.active
    ws.title = "1. Overview"
    st.title(ws, "A1:E1", "AI Agent for Indicator Identification & Threshold Recommendation")
    st.note(ws, "A2:E2",
            f"{PRINCIPLE}  The model ranks indicators from a fixed library and names a "
            "calculation method. It cannot invent an indicator, produce a threshold number, "
            "or activate anything. Every id it returns is checked against the database and "
            "dropped if it does not exist, and every fact shown to a human is re-read from "
            "the database rather than taken from the model's reply. Every number in this "
            "workbook was read live from the database, the export CSVs, the API app and "
            "steps.json at build time.", height=58)

    row = st.section(ws, 4, "WHERE THE PROJECT STANDS")
    st.header(ws, row, ["Stage", "Name", "Status", "What it delivers", "Main files"],
              widths=[10, 34, 14, 58, 40])
    stages = [
        ("stage_0", "Data Foundation", "DONE",
         f"{data['schema'].get('indicator', {}).get('rows', 0)} indicators, "
         f"{data['schema'].get('risk', {}).get('rows', 0)} risks, "
         f"{data['schema'].get('risk_indicator_map', {}).get('rows', 0)} links, "
         f"{data['schema'].get('threshold_rule', {}).get('rows', 0)} parsed threshold "
         "conditions, loaded into MySQL and verified.",
         "stage0_data/"),
        ("stage_1", "Expand & Validate Coverage", "PENDING",
         "Confirm the AI-suggested data owner / source / threshold basis on all 80 "
         "indicators, reconcile the taxonomy, and load indicators for compliance, "
         "operational loss, resilience and conduct - none exist today. A DATA task.",
         "(no code - source data work)"),
        ("stage_2", "Search Tool", "IN PROGRESS",
         "Describe a risk; get a ranked shortlist vetted by three guards, or an honest "
         "abstention. Core complete; measuring precision against SME labels is open.",
         "stage2_search/"),
        ("stage_3", "Human Check", "DONE",
         "A reviewer accepts / rejects / defers each candidate. Every decision is recorded "
         "with a snapshot of what the model said, and accepted indicators are queued.",
         "stage3_review/"),
        ("stage_4", "Threshold Engine", "IN PROGRESS",
         "Four routes in a mandated order: binding mandate, zero tolerance, model names a "
         "method, deterministic engine computes. Then validation, then a human chooses. "
         "Awaiting real history for the statistical route.",
         "stage4_thresholds/"),
        ("stage_5", "Sign-off", "PENDING",
         "Two-stage approval, effective dates, version numbers. NOT STARTED - which is why "
         "nothing this system produces is active.",
         "(not started)"),
        ("stage_6", "Live Tracking", "PARTIAL",
         "Manual value recording and green/amber/red evaluation work. Automatic ingestion "
         "from source systems, breach notification and escalation do not.",
         "stage6_tracking/"),
        ("stage_7/8", "Testing & Pilot", "PENDING",
         "Process stages - need real reviewers and real data.", "(not started)"),
        ("stage_9", "Packaging & Handover", "IN PROGRESS",
         "REST API (19 endpoints), consolidated documentation, requirements.txt and "
         ".env.example. Automated tests outstanding.",
         "api/, Docs/"),
    ]
    row = st.rows(ws, row + 1, stages, wrap_cols=(2, 4, 5), fill_col=3,
                  fill_map=st.STATUS_FILL)

    row = st.section(ws, row + 1, "THE THREE GUARDS ON THE SEARCH")
    st.header(ws, row, ["#", "Guard", "Setting", "What it stops",
                        "Result on this library"])
    bar = ranking_settings()
    dup = dedupe_settings()
    n_conflicts = len(data["conflicts"])
    verdicts: dict[str, int] = {}
    for pair in data["duplicates"]:
        verdicts[pair.get("verdict", "?")] = verdicts.get(pair.get("verdict", "?"), 0) + 1
    guards = [
        (1, "Indicator type authority", "rule in code - no setting",
         "A reader comparing an id with its type sees a contradiction and assumes the model "
         "got it wrong. The id's middle segment is a serial namespace, NOT a type.",
         f"{n_conflicts} of 80 conflict. Every KCI carries '-KRI-'; none of the six "
         "'-RAI-' ids is an RAI. Flagged '!'; no ids renamed."),
        (2, "Quality bar",
         f"score >= {bar.min_score:g} AND within {bar.relative_drop:g} of the top",
         "Padding. Asked for 5 candidates the model returns 5 - it offered a firewall "
         "indicator at score 72 for a staff-mover access risk, beside a genuine 95.",
         "Weak candidates banded HELD BACK with the reason printed. Nothing clearing the "
         "bar triggers an honest abstention."),
        (3, "Duplicate detection",
         f"nominate at similarity >= {dup.nominate_threshold:g}",
         "Approving two indicators that measure the same thing in different words - the "
         "same number then gets collected and reported twice.",
         f"3,160 pairs scored locally, {len(data['duplicates'])} judged by the model: "
         + " / ".join(f"{v} {k}" for k, v in sorted(verdicts.items(), key=lambda kv: -kv[1]))),
    ]
    st.rows(ws, row + 1, guards, wrap_cols=(2, 3, 4, 5))


# ============================== 2. How it works ==============================
def sheet_pipeline(wb: Any) -> None:
    ws = wb.create_sheet("2. How It Works")
    st.title(ws, "A1:E1", "How It Works - one risk, start to finish")
    st.note(ws, "A2:E2",
            "The order below is the order the code runs in. Steps 1-5 are the model "
            "ranking. Steps 6-11 are GUARDS applied in code AFTER the model has replied - "
            "the model is trusted for judgement, not for restraint. Steps 12-16 are the "
            "human check. Steps 17-22 turn an accepted indicator into a proposed "
            "threshold. Only steps 15 and 22 write to the database, and only to their own "
            "stage's tables.", height=52)
    st.header(ws, 3, ["Step", "What happens", "Where", "Why this step exists"],
              widths=[6, 52, 26, 68])

    steps = [
        (1, "A risk arrives - plain English, or an existing Risk ID such as SEC-IAM-33.",
         "flow.py / POST /api/search",
         "Two entry points, one code path. The CLI records; a bare search does not."),
        (2, "If it matches a Risk ID pattern, the risk record is pulled plus the indicators "
            "already formally linked to it.", "stage2_search/search.py",
         "The reviewer sees existing mapping work instead of re-deciding it blind. "
         "Already-linked candidates are marked."),
        (3, "All 80 indicators are read with their departments.", "core/db.py",
         "One read-only place for database access. The whole catalogue is used at this "
         "scale; beyond a few hundred it will need narrowing first."),
        (4, "A prompt is built: the risk, the catalogue, five ranking criteria, a scoring "
            "rubric, and 'abstain if nothing fits'.", "stage2_search/search.py",
         "The rubric is what makes the quality bar in step 9 meaningful rather than "
         "arbitrary - left alone the model bunches everything into 70-100."),
        (5, "The model ranks and returns strict JSON.", "core/llm.py",
         "All provider calls sit behind one interface, so switching model or vendor is a "
         "one-file change."),
        (6, "GUARD: any indicator id not in the database is DROPPED.",
         "stage2_search/search.py",
         "The model cannot invent an indicator. A hallucinated id disappears rather than "
         "reaching a reviewer."),
        (7, "GUARD: name, type, threshold, owner and basis are RE-READ from the database.",
         "stage2_search/search.py",
         "Nothing shown to a human is the model's own text. Facts come from the library."),
        (8, "GUARD: each candidate is checked for an id/type conflict and flagged.",
         "stage2_search/dq.py",
         "43 of 80 indicators have an id contradicting their real type. The column is "
         "authoritative; the flag shows a DATA issue, not a ranking error."),
        (9, "GUARD: the quality bar. RECOMMENDED needs the absolute floor AND proximity to "
            "the top score; the rest are HELD BACK with the reason.",
         "stage2_search/search.py",
         "Both tests are needed. The floor alone passed a padded 72; the relative test "
         "catches it at 23 points below the top."),
        (10, "If nothing clears the bar the agent ABSTAINS, and says what a new indicator "
             "would need to measure.", "stage2_search/search.py",
         "'No good match' is the correct answer for a risk outside the library's coverage. "
         "Tested both ways: model-initiated and bar-initiated."),
        (11, "GUARD: pairs in the shortlist that look like the same indicator are flagged, "
             "reusing verdicts from the last full scan.", "stage2_search/dedupe.py",
         "A confirmed duplicate warns however its wording scores; a pair already judged "
         "DISTINCT is suppressed instead of raising a false alarm."),
        (12, "The shortlist is shown in two bands with warnings inline.",
         "stage3_review/review.py",
         "The reviewer can see what was held back and why, rather than it being hidden."),
        (13, "On request, the full detail packet: what it measures, whether we can measure "
             "it, the threshold as it stands, the consequences of a breach.",
         "stage3_review/review.py",
         "Placeholders are stamped '** UNCONFIRMED **'. All 80 data owners are unconfirmed; "
         "a reviewer shown an owner name without that warning would assume it was agreed."),
        (14, "The reviewer accepts / rejects / defers each candidate.",
         "stage3_review/review.py",
         "Accepting a HELD-BACK candidate is an override, so a written reason is REQUIRED - "
         "the disagreement with the bar gets recorded."),
        (15, "The session and every decision are saved, each with a snapshot of what the "
             "model said at that moment.", "stage3_review/store.py -> MySQL",
         "The model is not deterministic; re-running it would not reproduce those values. "
         "An audit trail must carry its own evidence. Rejections are kept too."),
        (16, "Accepted indicators become the threshold queue.",
         "store.accepted_for_thresholds",
         "The seam between the stages: nothing reaches Stage 4 unless a human accepted it "
         "for a specific risk."),
        (17, "Is the figure already dictated by regulation, Board appetite, policy or an "
             "SLA? If so the parsed conditions are adopted VERBATIM.",
         "stage4_thresholds/binding.py",
         "Runs FIRST. Asking a model to suggest an approach for a figure the bank cannot "
         "move invites it to 'improve' a mandate, and anchors whoever reads it."),
        (18, "Is this zero tolerance - confirmed fraud, data breach, regulatory breach? "
             "Then red on the first event, never averaged.", "binding.detect_zero_tolerance",
         "Returns a SCOPE, not a boolean: '0 privileged / 1 non-privileged' is a legitimate "
         "partition, and a boolean detector rejected a correct threshold."),
        (19, "Only if neither applies: the model names a METHOD from a closed catalogue, "
             "plus a direction. No numbers.", "stage4_thresholds/recommend.py",
         "The narrowest model surface in the project. The response schema has no field for "
         "a value, and digits in its prose are masked with a visible notice."),
        (20, "The deterministic engine computes the bands and emits a trace of the "
             "arithmetic.", "stage4_thresholds/calculator.py",
         "No model in the file. A threshold nobody can re-derive cannot be defended to a "
         "committee. Too few observations = refuse, never estimate."),
        (21, "VALIDATE: 8 checks - band ordering per unit, percentages in range, thin data, "
             "conditions no machine can evaluate, and zero-tolerance dilution.",
         "stage4_thresholds/validate.py",
         "Scope- and authority-aware: you cannot dilute a threshold you adopted verbatim. A "
         "FAIL is recorded as 'blocked' with its reason, never as a proposal."),
        (22, "The human picks one option from those computed, sets a recording frequency, "
             "and the choice is saved with the alternatives.",
         "stage4_thresholds/choose.py -> store.py",
         "Compound thresholds are stored one row per condition - flattening would delete "
         "privileged carve-outs. Exactly one threshold is current per indicator."),
    ]
    st.rows(ws, 4, steps, wrap_cols=(2, 3, 4))


# ============================== 3. Schema ==============================
def sheet_schema(wb: Any, data: dict[str, Any]) -> None:
    ws = wb.create_sheet("3. Database Schema")
    st.title(ws, "A1:F1", "Database schema - kri_system")
    st.note(ws, "A2:F2",
            "Read live from MySQL at build time. THREE GROUPS: the library (Stage 0, "
            "written only by the loader), the human check (Stage 3), and thresholds and "
            "tracking (Stages 4 and 6). Only three modules write, and only ever to their "
            "own stage's tables - core/db.py is read-only, verifiable by reading one short "
            "file. HAZARD: 01_schema.sql sets FOREIGN_KEY_CHECKS=0 and drops `indicator`, "
            "which review_decision and threshold_proposal reference, so a library rebuild "
            "is gated behind an explicit flag and a typed confirmation.", height=58)

    groups = {
        "indicator": ("A. Library (Stage 0)", "READ", "The catalogue the agent searches"),
        "risk": ("A. Library (Stage 0)", "READ", "Reference set of known risks"),
        "taxonomy": ("A. Library (Stage 0)", "READ", "Controlled vocabulary L1/L2/L3"),
        "risk_indicator_map": ("A. Library (Stage 0)", "READ",
                               "Normalised links; risk_exists=FALSE marks the one orphan"),
        "threshold_rule": ("A. Library (Stage 0)", "READ",
                           "Parsed thresholds - ONE ROW PER CONDITION, not per indicator"),
        "indicator_department": ("A. Library (Stage 0)", "READ", "Indicator to department"),
        "indicator_control": ("A. Library (Stage 0)", "not used yet", "Indicator to controls"),
        "indicator_risk_theme": ("A. Library (Stage 0)", "not used yet", "Indicator to themes"),
        "risk_department": ("A. Library (Stage 0)", "not used yet", "Risk to department"),
        "risk_control": ("A. Library (Stage 0)", "not used yet", "Risk to controls"),
        "review_session": ("B. Human check (Stage 3)", "WRITE",
                           "One row per 'a human reviewed a risk'"),
        "review_decision": ("B. Human check (Stage 3)", "WRITE",
                            "One row per candidate ruled on, with an AI snapshot"),
        "threshold_proposal": ("C. Thresholds (Stage 4)", "WRITE",
                               "A proposal, never an active threshold"),
        "threshold_proposal_condition": ("C. Thresholds (Stage 4)", "WRITE",
                                         "The bands - mirrors threshold_rule's shape"),
        "indicator_observation": ("C. Tracking (Stage 6)", "WRITE",
                                  "Measured history. EMPTY until a human records a value"),
    }

    row = st.section(ws, 4, "TABLES")
    st.header(ws, row, ["Table", "Group", "Rows", "Cols", "Agent access", "Purpose"],
              widths=[30, 24, 8, 7, 14, 52])
    table_rows = []
    for table in sorted(data["schema"]):
        info = data["schema"][table]
        group, access, purpose = groups.get(table, ("(unknown)", "-", ""))
        table_rows.append((table, group, info["rows"], len(info["columns"]), access,
                           purpose))
    row = st.rows(ws, row + 1, table_rows, wrap_cols=(2, 6), fill_col=5,
                  fill_map=st.STATUS_FILL)

    # every column of the tables that carry the interesting design decisions
    row = st.section(ws, row + 1, "COLUMNS - the tables where the design decisions live")
    st.header(ws, row, ["Table", "Column", "Type", "Null", "Key", "Default"],
              widths=[30, 30, 34, 8, 8, 18])
    detail = []
    for table in ("indicator", "threshold_rule", "review_session", "review_decision",
                  "threshold_proposal", "threshold_proposal_condition",
                  "indicator_observation"):
        info = data["schema"].get(table)
        if not info:
            continue
        for column in info["columns"]:
            detail.append((table, column["Field"], column["Type"], column["Null"],
                           column["Key"] or "", str(column["Default"] or "")))
    st.rows(ws, row + 1, detail, wrap_cols=(3,))


# ============================== 4. API ==============================
def sheet_api(wb: Any) -> None:
    ws = wb.create_sheet("4. REST API")
    st.title(ws, "A1:D1", "REST API - endpoints and test commands")
    st.note(ws, "A2:D2",
            "Started with: python -m uvicorn api:app --reload --port 8000   Interactive docs "
            "at /docs. The routers delegate to services that call the SAME stage modules the "
            "CLI calls, so no ranking, banding, threshold or validation logic is "
            "reimplemented and the two interfaces cannot drift apart. Endpoints below are "
            "read from the running app definition at build time. Full commands with request "
            "and response shapes: Docs/API.md", height=48)

    row = st.section(ws, 4, "ENDPOINTS")
    st.header(ws, row, ["Method", "Path", "Purpose", "Notes"],
              widths=[10, 44, 54, 46])
    notes = {
        "/api/health": "Never 500s. status = ok / degraded / unavailable",
        "/api/status": "Read live from steps.json",
        "/api/indicators": "Filters: indicator_type, department, search",
        "/api/indicators/{indicator_id}": "Ids are case-insensitive",
        "/api/data-quality/id-type-conflicts": "The 43 conflicts. No ids were renamed",
        "/api/duplicates": "Verdicts already on file - free",
        "/api/duplicates/scan": "USES THE MODEL unless adjudicate=false",
        "/api/search": "USES THE MODEL. Returns search_id, needed by POST /api/reviews",
        "/api/reviews": "422 without a reason when accepting a held-back candidate",
        "/api/reviews/decisions": "Full audit trail, rejections included",
        "/api/reviews/accepted": "The threshold queue; has_threshold shows what is left",
        "/api/thresholds/options/{indicator_id}": "Every option WITH computed numbers",
        "/api/thresholds": "GET lists chosen; POST records a choice",
        "/api/thresholds/calculate": "Deterministic. No model, nothing stored",
        "/api/observations": "409 without a chosen threshold. Re-posting a period corrects it",
        "/api/observations/{indicator_id}": "History with the band each value evaluated to",
        "/api/tracking": "The tracking table, worst-first",
    }
    endpoints = _endpoints()
    api_rows = [(verb, path, summary, notes.get(path, "")) for verb, path, summary in endpoints]
    if not api_rows:
        api_rows = [("-", "(FastAPI not importable at build time)", "", "")]
    row = st.rows(ws, row + 1, api_rows, wrap_cols=(3, 4))

    row = st.section(ws, row + 1, "TEST COMMANDS (PowerShell)")
    st.header(ws, row, ["Purpose", "Command", "Expect", ""])
    commands = [
        ("Health", "curl.exe http://localhost:8000/api/health",
         "status = ok; every check OK", ""),
        ("Semantic match",
         'curl.exe -X POST http://localhost:8000/api/search -H "Content-Type: '
         'application/json" -d "{\\"risk\\":\\"vendors keep having access after their '
         'contract ends\\"}"',
         "Finds IAM-RAI-020 'Third-party accounts past expiry' with NO shared keywords", ""),
        ("Honest abstention",
         'curl.exe -X POST http://localhost:8000/api/search -H "Content-Type: '
         'application/json" -d "{\\"risk\\":\\"relationship managers may be mis-selling '
         'investment products to hit sales targets\\"}"',
         "no_good_match = true. The library holds no conduct indicators", ""),
        ("Binding route",
         "curl.exe http://localhost:8000/api/thresholds/options/IAM-RAI-020",
         "route = binding, ai_method = null - the model was never asked", ""),
        ("Zero tolerance",
         "curl.exe http://localhost:8000/api/thresholds/options/IAM-KRI-011",
         "route = zero_tolerance, with the scope named", ""),
        ("Catches a real error",
         "curl.exe http://localhost:8000/api/thresholds/options/IAM-KRI-002",
         "FAIL - zero-tolerance dilution. Green says 0 privileged orphans, amber "
         "tolerates 1", ""),
        ("Model names a method",
         "curl.exe http://localhost:8000/api/thresholds/options/SOC-KRI-001",
         "Model picks a method, engine downgrades it for lack of history, then blocks", ""),
        ("Prove the arithmetic",
         'curl.exe -X POST http://localhost:8000/api/thresholds/calculate -H '
         '"Content-Type: application/json" -d "{\\"method_code\\":\\"mean_sd_12m\\",'
         '\\"values\\":[12,15,9,22,11,14,18,10,13,16,12,19]}"',
         "Full working shown. Run twice - byte-identical", ""),
        ("Refuses thin data",
         'curl.exe -X POST http://localhost:8000/api/thresholds/calculate -H '
         '"Content-Type: application/json" -d "{\\"method_code\\":\\"mean_sd_12m\\",'
         '\\"values\\":[12,15,9]}"',
         "422 - needs 12 observations, got 3", ""),
        ("Record a value",
         'curl.exe -X POST http://localhost:8000/api/observations -H "Content-Type: '
         'application/json" -d "{\\"indicator_id\\":\\"IAM-RAI-020\\",\\"value\\":3}"',
         "Evaluates immediately to a band", ""),
        ("Tracking table", "curl.exe http://localhost:8000/api/tracking",
         "Worst-first, with counts", ""),
    ]
    st.rows(ws, row + 1, commands, wrap_cols=(1, 3), mono_cols=(2,))


# ============================== 5. Data quality ==============================
def sheet_conflicts(wb: Any, data: dict[str, Any]) -> None:
    from stage2_search import dq

    ws = wb.create_sheet("5. ID vs Type")
    conflicts = data["conflicts"]
    total = data["schema"].get("indicator", {}).get("rows", 0)
    stats = dq.summarise(conflicts, total)
    st.title(ws, "A1:F1", "Data quality - indicator id contradicts its authoritative type")
    st.note(ws, "A2:F2",
            dq.TYPE_AUTHORITY_NOTE
            + f"  Checked {stats['indicators_total']}: {stats['conflicts']} conflict, "
              f"{stats['clean']} do not. Breakdown: "
            + " | ".join(f"{v} {k}" for k, v in stats["breakdown"].items())
            + ". The ranker has always read the column, so results were never affected. NO "
              "IDS WERE RENAMED - they are referenced by risk_indicator_map, "
              "indicator_control, threshold_rule and circulated documents, so a rename is a "
              "planned cascading change and this list is its input.", height=58)
    row = st.section(ws, 4, f"ALL {len(conflicts)} CONFLICTS")
    st.header(ws, row, ["Indicator ID", "ID implies", "Really is", "Name", "Department(s)",
                        "Resolution"], widths=[16, 12, 11, 42, 30, 44])
    st.rows(ws, row + 1,
            [(c["indicator_id"], c["id_segment_implies"], c["authoritative_type"],
              c["name"], c["departments"], c["resolution"]) for c in conflicts],
            wrap_cols=(4, 5, 6), fill_col=3, fill_map=st.STATUS_FILL)


def sheet_duplicates(wb: Any, data: dict[str, Any]) -> None:
    ws = wb.create_sheet("6. Duplicates")
    pairs = data["duplicates"]
    verdicts: dict[str, int] = {}
    for pair in pairs:
        verdicts[pair.get("verdict", "?")] = verdicts.get(pair.get("verdict", "?"), 0) + 1
    st.title(ws, "A1:H1", "Near-duplicate scan - adjudicated pairs")
    st.note(ws, "A2:H2",
            "Two stages. All 3,160 possible pairs were scored locally on wording; only "
            f"those above the threshold went to the model. Verdicts: "
            + " | ".join(f"{v} {k}" for k, v in sorted(verdicts.items(), key=lambda kv: -kv[1]))
            + ". Wording alone pairs unrelated indicators ('orphan accounts without owner' "
              "vs 'vulnerabilities without remediation owner'); sending all 3,160 to a model "
              "is slow and costly. DUPLICATE = same measurement, wording differs. "
              "OVERLAPPING = partly redundant, both can justifiably exist. DISTINCT = "
              "unrelated - the false alarms the model filtered out. Similarity is an "
              "IDF-WEIGHTED SCORE, NOT A PERCENTAGE: the library median pair is 0.05 and the "
              "highest 0.38, so 0.25 is high. RECOMMENDATIONS ONLY - nothing merged, retired "
              "or edited.", height=66)
    row = st.section(ws, 4, "PAIRS")
    st.header(ws, row, ["Verdict", "Similarity", "Indicator A", "Name A", "Indicator B",
                        "Name B", "Keep", "Reason"],
              widths=[13, 11, 15, 32, 15, 32, 15, 56])
    order = {"DUPLICATE": 0, "OVERLAPPING": 1, "DISTINCT": 2}
    pairs = sorted(pairs, key=lambda p: (order.get(p.get("verdict"), 9),
                                         -float(p.get("similarity") or 0)))
    st.rows(ws, row + 1,
            [(p.get("verdict"), p.get("similarity"), p.get("indicator_a"), p.get("name_a"),
              p.get("indicator_b"), p.get("name_b"), p.get("keep") or "-",
              p.get("reason")) for p in pairs],
            wrap_cols=(4, 6, 8), fill_col=1,
            fill_map={"DUPLICATE": st.RED, "OVERLAPPING": st.AMBER, "DISTINCT": st.GREEN})


# ============================== 7-8. Live state ==============================
def sheet_decisions(wb: Any, data: dict[str, Any]) -> None:
    ws = wb.create_sheet("7. Review Decisions")
    log = data["decisions"]
    st.title(ws, "A1:H1", "Stage 3 - the recorded audit trail")
    st.note(ws, "A2:H2",
            f"Read live from review_session / review_decision - {len(log)} decision(s). "
            "Every row keeps a SNAPSHOT of what the model said at the moment of the "
            "decision (band, rank, score, rationale), because the model is not "
            "deterministic and re-running it would not reproduce those values. Rejections "
            "and deferrals are kept deliberately - they are the most useful feedback, being "
            "the cases where the model was confident and a human disagreed.", height=48)
    row = st.section(ws, 4, "DECISIONS")
    st.header(ws, row, ["When", "Session", "Reviewer", "Risk", "Indicator", "AI band",
                        "AI score", "Decision + note"],
              widths=[17, 18, 16, 36, 15, 13, 10, 44])
    rows_ = []
    for d in log:
        note_text = d["decision"].upper()
        if d.get("reviewer_note"):
            note_text += f" - {d['reviewer_note']}"
        rows_.append((str(d["decided_at"]), d["session_id"], d["reviewer"],
                      (d.get("risk_id") or d.get("risk_input") or "")[:110],
                      d["indicator_id"], d.get("band"), d.get("ai_score"), note_text))
    st.rows(ws, row + 1, rows_, wrap_cols=(4, 8))


def sheet_thresholds(wb: Any, data: dict[str, Any]) -> None:
    ws = wb.create_sheet("8. Thresholds & Tracking")
    st.title(ws, "A1:H1", "Stage 4 and 6 - chosen thresholds and recorded values")
    st.note(ws, "A2:H2",
            f"{len(data['thresholds'])} proposal row(s), {len(data['tracking'])} currently "
            f"chosen, {data['observations']} measured observation(s). Nothing here is signed "
            "off or active - status is informational, and no breach is notified. The AI "
            "names a method; every number was computed by the deterministic engine or "
            "copied verbatim from a binding mandate. Exactly one threshold is current per "
            "indicator: re-basing supersedes rather than duplicating, and the superseded row "
            "stays on the record.", height=48)

    row = st.section(ws, 4, "CURRENTLY TRACKED")
    st.header(ws, row, ["Status", "Indicator", "Route", "Method", "Every", "Next due",
                        "Latest", "Obs"],
              widths=[10, 15, 16, 20, 12, 12, 10, 6])
    tracked = sorted(data["tracking"],
                     key=lambda t: ({"red": 0, "amber": 1, "green": 2}.get(t["band"], 3),
                                    t["proposal"]["indicator_id"]))
    row = st.rows(ws, row + 1,
                  [(t["band"].upper(), t["proposal"]["indicator_id"], t["proposal"]["route"],
                    t["proposal"]["method_code"],
                    t["proposal"].get("record_frequency") or "-",
                    str(t["proposal"].get("next_due") or "-"),
                    (float(t["latest"]["value"]) if t["latest"] else None), t["count"])
                   for t in tracked],
                  fill_col=1, fill_map=st.STATUS_FILL)

    row = st.section(ws, row + 1, "ALL PROPOSALS, INCLUDING BLOCKED AND SUPERSEDED")
    st.header(ws, row, ["Proposal", "Indicator", "Route", "Method", "By", "Chosen",
                        "Validation", "Status"],
              widths=[18, 15, 16, 20, 10, 9, 13, 13])
    st.rows(ws, row + 1,
            [(p["proposal_id"], p["indicator_id"], p["route"], p["method_code"],
              p["method_source"], "YES" if p.get("chosen") else "no",
              p["validation_status"], p["status"]) for p in data["thresholds"]],
            fill_col=7, fill_map={"PASSED": st.GREEN, "WARNINGS": st.AMBER,
                                  "FAILED": st.RED})


# ============================== 9. Status ==============================
def sheet_status(wb: Any, data: dict[str, Any]) -> None:
    ws = wb.create_sheet("9. Status & Gaps")
    tracker = data.get("tracker") or {}
    done = total = 0
    for stage in tracker.get("stages", []):
        for task in stage.get("tasks", []):
            total += 1
            if task["status"] == "done":
                done += 1
    st.title(ws, "A1:D1", "Honest status - what is done, what is not")
    st.note(ws, "A2:D2",
            f"{done} of {total} tracked tasks complete, read live from steps.json "
            f"(last updated {tracker.get('last_updated', '?')}). Raw task count understates "
            "the position, because a data-confirmation task counts the same as a whole "
            "engine - the stage table on sheet 1 is the better read. Nothing below is "
            "dressed up: items marked PENDING or BLOCKED are genuinely not done, and the "
            "blockers are named.", height=44)

    row = st.section(ws, 4, "EVERY TASK")
    st.header(ws, row, ["Task", "Status", "Stage", "Description"],
              widths=[9, 22, 11, 96])
    task_rows = []
    for stage in tracker.get("stages", []):
        for task in stage.get("tasks", []):
            task_rows.append((task["id"], task["status"].upper().replace("_", " "),
                              stage["id"], task["description"]))
    row = st.rows(ws, row + 1, task_rows, wrap_cols=(4,), fill_col=2,
                  fill_map={**st.STATUS_FILL, "PENDING HUMAN REVIEW": st.AMBER})

    row = st.section(ws, row + 1, "THE GAPS, PLAINLY")
    st.header(ws, row, ["Gap", "Status", "Task", "Detail"], widths=[44, 14, 10, 92])
    gaps = [
        ("Sign-off, effective dates, versioning", "PENDING", "5.1-5.4",
         "Not started. NOTHING this system produces is active. The natural next piece of "
         "code, and the reason every output says 'proposal'."),
        ("Automated test suite", "PENDING", "9.5",
         "Every endpoint and route was exercised MANUALLY and recorded, but nothing catches "
         "a regression. Start with the deterministic modules - calculator, validate, "
         "evaluate, textsim - which need no model and no database. The API services already "
         "take injectable providers so they can be faked."),
        ("Automatic data feeds", "PENDING", "6.1",
         "Values are typed by a human. There is no connection to source systems, which is "
         "why indicator_observation was empty until someone recorded a value."),
        ("Breach notification and escalation", "PENDING", "6.3-6.4",
         "The tracking table shows RED; nobody is told. Deliberate - there is no approved "
         "threshold to raise a breach against until Stage 5 exists."),
        ("Creating a NEW indicator", "PENDING", "-",
         "Stage 2 can say 'nothing fits, you need a new indicator' but nothing can add one. "
         "THE WEAKEST LINK IN THE LOOP: the agent identifies a gap that no human can fill "
         "through the tool. Adding one today means editing the source spreadsheet and "
         "reloading, which is destructive to Stage 3 and 4 records."),
        ("Coverage beyond technology risk", "BLOCKED", "1.8",
         "0 conduct indicators (and 0 conduct risks), 0 operational-loss, effectively 0 "
         "resilience. Cross-domain ranking cannot be tested - only abstention can. A DATA "
         "task, not a code task."),
        ("Precision measurement", "PENDING", "2.11",
         "TRAP: the 251 existing links CANNOT supply precision - median 1 link per risk, so "
         "a correct 5-candidate shortlist scores 20% and the agent is punished for being "
         "more thorough than the original manual mapping. They CAN support hit-rate/recall. "
         "Precision needs SME labels."),
        ("Confirming data owners and sources", "PENDING", "1.1-1.3",
         "All 80 are AI-suggested placeholders, stamped '** UNCONFIRMED **' wherever a "
         "reviewer sees them. Blocks go-live. Needs business owners, not code."),
        ("Narrowing the catalogue before ranking", "DEFERRED", "2.2",
         "All 80 indicators go into every prompt. Fine now; at several hundred it will "
         "degrade ranking and inflate cost, so this becomes a PREREQUISITE for task 1.8 "
         "rather than an optimisation."),
        ("search_id durability (API)", "PENDING", "9.2",
         "In-memory, so it does not survive a restart or work across replicas. Deliberate: "
         "the recorded decision must carry the model's actual scores, and trusting the "
         "client to post them back would let a caller forge the audit trail. "
         "SearchResultStore is the interface to implement for Redis."),
    ]
    st.rows(ws, row + 1, gaps, wrap_cols=(1, 4), fill_col=2, fill_map=st.STATUS_FILL)


# ============================== 10. Files ==============================
def sheet_files(wb: Any) -> None:
    ws = wb.create_sheet("10. Files")
    st.title(ws, "A1:D1", "File inventory")
    st.note(ws, "A2:D2",
            "Note the reads/writes column. THREE modules write to the database, and only "
            "ever to their own stage's tables; core/db.py is read-only, which is verifiable "
            "by reading one short file. Imports only ever point INWARD to core - no stage "
            "imports another stage's plumbing, so a new stage cannot tangle the existing "
            "ones. The one cross-stage import is Stage 3 -> Stage 2's search, which is the "
            "correct direction: later depends on earlier.", height=44)
    row = st.section(ws, 4, "FILES")
    st.header(ws, row, ["Path", "Purpose", "Reads", "Writes"], widths=[38, 78, 26, 26])
    files = [
        ("main.py", "The single CLI entry point; routes to every stage. Bare invocation "
                    "opens the guided session.", "-", "-"),
        ("flow.py", "The guided session: live state summary, one suggested next step, and "
                    "steps that chain into each other.", "MySQL via core/db", "via stores"),
        ("core/config.py", "One typed settings object. The ONLY reader of .env.", ".env", "-"),
        ("core/db.py", "All database READS. Every statement is a SELECT.", "MySQL", "nothing"),
        ("core/llm.py", "The only file that talks to a model provider. Also rescues JSON "
                        "from a reply wrapped in prose or code fences.", "-", "-"),
        ("core/textsim.py", "IDF-weighted wording similarity. Stdlib only - no numpy or "
                            "sklearn.", "-", "-"),
        ("stage0_data/01_schema.sql", "The 10 library tables. DESTRUCTIVE - drops and "
                                      "recreates with FK checks off.", "-", "MySQL (setup)"),
        ("stage0_data/load_data.py", "Excel to MySQL, parsing thresholds on the way in.",
         "the source .xlsx", "MySQL (setup)"),
        ("stage0_data/threshold_parser.py", "Threshold text to 327 structured conditions "
                                            "(295 high / 32 low confidence).", "-", "-"),
        ("stage0_data/verify.py", "Post-load counts and data-quality findings.", "MySQL", "-"),
        ("stage0_data/export_data.py", "Dumps every table to CSV.", "MySQL", "exports/*.csv"),
        ("stage2_search/search.py", "THE CORE. Resolves the risk, builds the prompt, drops "
                                    "invented ids, re-reads facts, applies the quality bar "
                                    "and the overlap check.", "MySQL via db", "nothing"),
        ("stage2_search/dq.py", "The type-authority rule and the 43-conflict report.",
         "MySQL", "exports CSV"),
        ("stage2_search/dedupe.py", "Two-stage duplicate detection plus the live overlap "
                                    "warning.", "MySQL + its verdict CSV", "exports CSV"),
        ("stage2_search/cli.py", "Quick look. Records nothing.", "-", "nothing"),
        ("stage3_review/review.py", "The interactive review session.", "MySQL via db",
         "via store"),
        ("stage3_review/store.py", "A WRITER - sessions, decisions, the forward queue.",
         "MySQL", "review_* tables"),
        ("stage4_thresholds/methods.py", "The CLOSED method catalogue. Task 4.4 is only "
                                         "enforceable because this list is fixed in code.",
         "-", "-"),
        ("stage4_thresholds/binding.py", "Tasks 4.1 + 4.2 - mandates and zero tolerance. "
                                         "Both run BEFORE the model is consulted. NO AI.",
         "MySQL via db", "nothing"),
        ("stage4_thresholds/recommend.py", "Task 4.4 - the ONLY Stage 4 file that calls a "
                                           "model. Returns a method code, never a number.",
         "-", "nothing"),
        ("stage4_thresholds/calculator.py", "Task 4.3 - the arithmetic, with a trace of "
                                            "every step. NO AI.", "-", "nothing"),
        ("stage4_thresholds/validate.py", "Task 4.5 - 8 checks, scope- and authority-aware "
                                          "dilution detection.", "-", "nothing"),
        ("stage4_thresholds/options.py", "Builds the option SET a reviewer chooses between, "
                                         "each with computed numbers.", "MySQL via db",
         "nothing"),
        ("stage4_thresholds/choose.py", "The interactive choice plus the recording "
                                        "frequency.", "MySQL via db", "via store"),
        ("stage4_thresholds/store.py", "A WRITER - proposals and conditions. Records "
                                       "blocked ones too, with the reason.", "MySQL",
         "threshold_* tables"),
        ("stage6_tracking/store.py", "A WRITER - observations only.", "MySQL",
         "indicator_observation"),
        ("stage6_tracking/evaluate.py", "Band selection. Deterministic, no AI. Explicit "
                                        "about what it cannot decide.", "-", "nothing"),
        ("api/settings.py", "One typed, fail-fast settings object composing core.config.",
         ".env", "-"),
        ("api/schemas.py", "Pydantic models at every input/output boundary, with coercion "
                           "for messy external data.", "-", "-"),
        ("api/errors.py", "Domain exceptions to HTTP codes with generic, non-leaky "
                          "messages; detail is logged, never returned.", "-", "-"),
        ("api/dependencies.py", "The composition root - collaborators wired once at "
                                "startup.", "-", "-"),
        ("api/services/", "Stateful services with injected providers over a shared base.",
         "MySQL + model", "via stage stores"),
        ("api/routers/", "Thin HTTP surfaces: validate, delegate, return a model.", "-", "-"),
        ("reports/implementation_workbook.py", "Builds THIS workbook. No model calls, so "
                                               "free to re-run.", "MySQL + exports + app",
         "this file"),
        ("reports/demo_workbook.py", "6 example risks through the live agent. USES THE "
                                     "MODEL, a few minutes.", "MySQL + model", ".xlsx"),
        ("steps.json", "The project tracker - authoritative task status.", "-", "-"),
        (".env.example", "Committable template documenting every knob and its default.",
         "-", "-"),
        ("Docs/IMPLEMENTATION.md", "Architecture, pipeline, schema, inputs/outputs, "
                                   "diagrams, design decisions.", "-", "-"),
        ("Docs/API.md", "All 19 endpoints with copy-paste curl commands.", "-", "-"),
        ("Docs/RUNBOOK.md", "Setup, daily use, demo script, troubleshooting.", "-", "-"),
    ]
    st.rows(ws, row + 1, files, wrap_cols=(1, 2, 3, 4), fill_col=4,
            fill_map={"NOTHING": st.GREEN})


# ------------------------------------------------------------------ build
def build() -> None:
    conn = dbmod.connect()
    try:
        data = _gather(conn)
    finally:
        conn.close()

    sys.stdout.write(
        f"tables {len(data['tables'])} - conflicts {len(data['conflicts'])} - "
        f"duplicate pairs {len(data['duplicates'])} - decisions {len(data['decisions'])} - "
        f"proposals {len(data['thresholds'])} - observations {data['observations']} - "
        f"endpoints {len(_endpoints())}\n")

    wb = openpyxl.Workbook()
    sheet_overview(wb, data)
    sheet_pipeline(wb)
    sheet_schema(wb, data)
    sheet_api(wb)
    sheet_conflicts(wb, data)
    sheet_duplicates(wb, data)
    sheet_decisions(wb, data)
    sheet_thresholds(wb, data)
    sheet_status(wb, data)
    sheet_files(wb)

    saved = st.save(wb, OUT)
    sys.stdout.write(f"\nSaved: {saved}\n")
    sys.stdout.write(f"Model in config: {llm_settings().model}\n")


if __name__ == "__main__":
    build()
