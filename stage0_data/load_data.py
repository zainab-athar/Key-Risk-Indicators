"""Load the KRI working-set Excel into the kri_system MySQL DB.

Idempotent: truncates the target tables first, so it can be re-run safely after schema
changes.

  python main.py init-db                        (does this plus the schema and verify)
  python -m stage0_data.load_data <path-to-xlsx>

Connection settings come from core.config, which loads .env. This module previously read
os.environ directly at import time, so running it in a fresh shell raised
KeyError: 'KRI_DB_PASS' even with a perfectly good .env sitting beside it - the file was
never read. Going through core.config means there is one place that resolves settings and
no way to bypass it.
"""
import sys

import openpyxl
import pymysql

from core.config import db_settings
from stage0_data.threshold_parser import parse_threshold


def _connection_kwargs() -> dict:
    """Resolved lazily, not at import, so importing this module cannot fail on config."""
    s = db_settings()
    return dict(host=s.host, port=s.port, user=s.user, password=s.password,
                database=s.database, charset="utf8mb4")

UNIT_MAP = {
    "Percentage": "Percentage",
    "Count": "Count",
    "Hours / days as defined": "Hours / days as defined",
}
BASIS_MAP = {
    "SLA": "SLA",
    "Historical Average": "Historical Average",
    "Risk Appetite": "Risk Appetite",
}

# The indicator TYPE column is the authoritative one - the whole id/type conflict finding
# and the type filters in the API rest on that. So it cannot be whatever the spreadsheet
# happened to contain: a typo'd 'KRl' or a stray 'KPI' would silently become the
# authoritative type of an indicator, and the conflict report would then compare a good id
# against a bad column and blame the id.
VALID_INDICATOR_TYPES = ("KRI", "KCI", "RAI")


def clean(v):
    if v is None:
        return None
    s = str(v).strip()
    return s if s else None


def split_semis(v):
    if not v:
        return []
    out, seen = [], set()
    for p in str(v).replace("\n", ";").split(";"):
        p = p.strip()
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


def enum_or_other(value, allowed):
    if value is None:
        return None
    return value if value in allowed else "Other"


def indicator_type_or_none(value, indicator_id, rejected):
    """The type if it is one of the three real ones, otherwise None - and RECORDED.

    Returning None rather than passing the value through means a bad type shows up as a
    missing type, which stage2_search.dq reports explicitly, instead of being laundered
    into an authoritative-looking value. Every rejection is collected and printed, because
    silently dropping the type of an indicator is worse than refusing to load it.
    """
    token = (value or "").strip().upper()
    if not token:
        return None
    if token in VALID_INDICATOR_TYPES:
        return token
    rejected.append(f"{indicator_id}: indicator_type {value!r} is not one of "
                    f"{'/'.join(VALID_INDICATOR_TYPES)} - stored as NULL")
    return None


def load(xlsx_path):
    """Load the workbook. Raises on anything it cannot handle, after saying what it did.

    THIS IS NOT ATOMIC, and the reason is worth stating rather than hiding. TRUNCATE is DDL
    in MySQL and causes an IMPLICIT COMMIT, so by the time the first row is inserted the old
    contents are already gone beyond any rollback. A failure part-way therefore leaves the
    library incomplete, not unchanged. Two things make that survivable:

      * the try/finally below always closes the connection, so a crash cannot leave a
        connection (and its zeroed FOREIGN_KEY_CHECKS) dangling against the server;
      * the failure message says explicitly that the tables were already cleared and the
        load must be re-run, instead of leaving a half-populated database looking loaded.

    Making it genuinely atomic means loading into staging tables and swapping them in with
    RENAME TABLE. That is the right end state and is recorded as such - it is a schema
    change rather than a tweak here, and this loader is run by one person on a fresh
    database, not concurrently against a live one.
    """
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)

    def sheet(name):
        ws = wb[name]
        rows = list(ws.iter_rows(values_only=True))
        h = list(rows[0])
        return h, rows[1:]

    conn = pymysql.connect(**_connection_kwargs())
    truncated = False
    rejected_types = []
    quarantined_rules = []
    try:
        cur = conn.cursor()

        # ---- clean slate (children first) ----
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in ["threshold_rule", "risk_indicator_map", "indicator_department",
                  "indicator_control", "indicator_risk_theme", "risk_department",
                  "risk_control", "indicator", "risk", "taxonomy"]:
            cur.execute(f"TRUNCATE TABLE {t}")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
        truncated = True

        n_thr_rules = _load_sheets(cur, sheet, rejected_types, quarantined_rules)
        conn.commit()
    except Exception as exc:                                   # noqa: BLE001
        if truncated:
            sys.stderr.write(
                f"\nLOAD FAILED: {type(exc).__name__}: {exc}\n"
                f"The target tables were already cleared before this failed (TRUNCATE "
                f"cannot be rolled back), so the library is now INCOMPLETE. Fix the cause "
                f"and re-run the load - do not run the pipeline against it as it stands. "
                f"'python -m stage0_data.verify' will confirm when the counts are right "
                f"again.\n")
        raise
    finally:
        conn.close()

    print(f"Loaded. threshold_rule rows inserted: {n_thr_rules}")
    for note in rejected_types:
        print(f"  [WARN] {note}")
    if quarantined_rules:
        print(f"  [WARN] {len(quarantined_rules)} threshold condition(s) had no "
              f"identifiable band and were NOT loaded as rules:")
        for note in quarantined_rules[:10]:
            print(f"           {note}")
        if len(quarantined_rules) > 10:
            print(f"           ... and {len(quarantined_rules) - 10} more")
        print("         The indicator's threshold_raw text still holds the original "
              "wording, so nothing was lost - but these need a human to band them.")
    return n_thr_rules


def _load_sheets(cur, sheet, rejected_types, quarantined_rules):
    """Insert every sheet. Split out so `load` reads as the transaction boundary it is."""
    # ---------------- TAXONOMY ----------------
    h, data = sheet("Taxonomy")
    ix = {name: h.index(name) for name in h}
    for r in data:
        cur.execute(
            "INSERT INTO taxonomy (taxonomy_id, level, l1_domain, l2_process, "
            "l3_activity, department, owner_role, system_app) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (clean(r[ix["Taxonomy ID"]]), clean(r[ix["Level"]]), clean(r[ix["L1 Domain"]]),
             clean(r[ix["L2 Process"]]), clean(r[ix["L3 Activity"]]), clean(r[ix["Department"]]),
             clean(r[ix["Owner Role"]]), clean(r[ix["System/Application"]])),
        )

    # ---------------- RISK ----------------
    h, data = sheet("Risk_Library")
    ix = {name: h.index(name) for name in h}

    def gi(r, name):  # get int or None
        v = r[ix[name]]
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    risk_ids = set()
    for r in data:
        rid = clean(r[ix["Risk ID"]])
        risk_ids.add(rid)
        cur.execute(
            "INSERT INTO risk (risk_id, title, statement, risk_category, l1_domain, "
            "l2_category, l3_category, inherent_impact, inherent_likelihood, inherent_band, "
            "residual_impact, residual_likelihood, residual_band, risk_owner, "
            "linked_indicator_ids, governance_route, validation_required, source_reference) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (rid, clean(r[ix["Risk Title"]]), clean(r[ix["Risk Statement (Cause – Event – Impact)"]]),
             clean(r[ix["Risk Category"]]), clean(r[ix["L1 Domain"]]), clean(r[ix["L2 Risk Category"]]),
             clean(r[ix["L3 Risk Category"]]), gi(r, "Inherent Impact (1-5)"), gi(r, "Inherent Likelihood (1-5)"),
             clean(r[ix["Inherent Risk Band"]]), gi(r, "Residual Impact (1-5)"), gi(r, "Residual Likelihood (1-5)"),
             clean(r[ix["Residual Risk Band"]]), clean(r[ix["Risk Owner"]]),
             clean(r[ix["Linked KRI/KCI IDs"]]), clean(r[ix["Governance Route"]]),
             clean(r[ix["Validation Required"]]), clean(r[ix["Source Reference"]])),
        )
        for d in split_semis(r[ix["Department(s)"]]):
            cur.execute("INSERT IGNORE INTO risk_department (risk_id, department) VALUES (%s,%s)", (rid, d))
        for c in split_semis(r[ix["Linked Control IDs"]]):
            cur.execute("INSERT IGNORE INTO risk_control (risk_id, control_id) VALUES (%s,%s)", (rid, c))

    # ---------------- INDICATOR ----------------
    h, data = sheet("Indicator_Library")
    ix = {name: h.index(name) for name in h}
    THEME = "Risk Theme (L2 Category)"
    THR = "Threshold (Green / Amber / Red)"
    n_thr_rules = 0
    for r in data:
        iid = clean(r[ix["Indicator ID"]])
        unit = enum_or_other(clean(r[ix["Unit"]]), UNIT_MAP)
        basis = enum_or_other(clean(r[ix["Threshold Basis"]]), BASIS_MAP)
        threshold_raw = clean(r[ix[THR]])
        cur.execute(
            "INSERT INTO indicator (indicator_id, name, indicator_type, risk_theme_raw, "
            "example_risk_scenario, definition, formula, unit, frequency, data_source, "
            "data_owner, threshold_basis, threshold_raw, evidence_requirement, trigger_action, "
            "escalation_route, report_to, status, validation_required, source_reference) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (iid, clean(r[ix["Indicator Name"]]),
             indicator_type_or_none(clean(r[ix["Indicator Type (KRI/KCI/RAI)"]]), iid,
                                    rejected_types),
             clean(r[ix[THEME]]), clean(r[ix["Example Risk Scenario"]]), clean(r[ix["Definition"]]),
             clean(r[ix["Formula"]]), unit, clean(r[ix["Frequency"]]), clean(r[ix["Data Source"]]),
             clean(r[ix["Data Owner"]]), basis, threshold_raw,
             clean(r[ix["Evidence / Data Quality Requirement"]]), clean(r[ix["Trigger Action"]]),
             clean(r[ix["Escalation Route"]]), clean(r[ix["Report To"]]), clean(r[ix["Status"]]),
             clean(r[ix["Validation Required"]]), clean(r[ix["Source Reference"]])),
        )
        for d in split_semis(r[ix["Department(s)"]]):
            cur.execute("INSERT IGNORE INTO indicator_department (indicator_id, department) VALUES (%s,%s)", (iid, d))
        for c in split_semis(r[ix["Linked Control IDs"]]):
            cur.execute("INSERT IGNORE INTO indicator_control (indicator_id, control_id) VALUES (%s,%s)", (iid, c))
        for th in split_semis(r[ix[THEME]]):
            cur.execute("INSERT IGNORE INTO indicator_risk_theme (indicator_id, risk_theme) VALUES (%s,%s)", (iid, th))

        # ---- structured thresholds ----
        for rule in parse_threshold(threshold_raw):
            # A condition with no band belongs to no traffic light, and every consumer
            # downstream assumes a band: Stage 4 carries conditions into a proposal grouped
            # by band, the validator checks green/amber/red ordering, and Stage 6 asks which
            # band a value falls into. A NULL-band row would be silently ignored by some of
            # those and crash others. It is quarantined out of threshold_rule and reported;
            # the wording survives in the indicator's own threshold_raw either way.
            if rule["band"] not in ("green", "amber", "red"):
                quarantined_rules.append(
                    f"{iid}: {(rule.get('raw_fragment') or '')[:70]!r}")
                continue
            cur.execute(
                "INSERT INTO threshold_rule (indicator_id, band, condition_seq, metric_label, "
                "operator, value_low, value_high, unit, join_to_next, parse_confidence, raw_fragment) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (iid, rule["band"], rule["condition_seq"], rule["metric_label"], rule["operator"],
                 rule["value_low"], rule["value_high"], rule["unit"], rule["join_to_next"],
                 rule["parse_confidence"], rule["raw_fragment"]),
            )
            n_thr_rules += 1

    # ---------------- RISK_INDICATOR_MAP ----------------
    h, data = sheet("Risk_Indicator_Map")
    ix = {name: h.index(name) for name in h}
    for r in data:
        rid = clean(r[ix["Risk ID"]])
        cur.execute(
            "INSERT INTO risk_indicator_map (map_id, risk_id, risk_title, indicator_id, "
            "indicator_name, indicator_type, mapping_source, risk_exists) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (clean(r[ix["Map ID"]]), rid, clean(r[ix["Risk Title"]]), clean(r[ix["Indicator ID"]]),
             clean(r[ix["Indicator Name"]]), clean(r[ix["Indicator Type"]]),
             clean(r[ix["Mapping Source"]]), rid in risk_ids),
        )

    return n_thr_rules


if __name__ == "__main__":
    load(sys.argv[1])
