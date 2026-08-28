"""Idempotent column additions for databases created before the choice/schedule fields.

MySQL has no `ADD COLUMN IF NOT EXISTS`, so this checks INFORMATION_SCHEMA and adds only
what is missing. A fresh install gets these columns straight from 06_stage4_schema.sql;
this exists so an EXISTING database gains them without dropping the table and losing
recorded proposals.

Called by `python main.py setup`, and safe to run any number of times.
"""
import sys

# column name -> DDL fragment
ADDITIONS = {
    "threshold_proposal": [
        ("chosen", "TINYINT(1) NOT NULL DEFAULT 0"),
        ("chosen_at", "DATETIME NULL"),
        ("chosen_by", "VARCHAR(255) NULL"),
        ("chosen_reason", "TEXT NULL"),
        ("record_frequency",
         "ENUM('daily','weekly','fortnightly','monthly','quarterly','semiannual',"
         "'annual','per_event') NULL"),
        ("next_due", "DATE NULL"),

        # ---- the concept paper's MINIMUM RECOMMENDATION RECORD (NG-03) ----------------
        # A threshold recommendation has to be complete enough to challenge, test and audit.
        # Bands plus a chooser's name is not that: without the breach action, the escalation
        # route and the residual-risk consequence, a committee cannot tell what happens when
        # the threshold is breached, and without provenance it cannot tell where the figure
        # came from. Stored ON the proposal rather than read from the indicator at display
        # time, because the indicator's text can change afterwards and the record must show
        # what was true when the threshold was set.
        ("breach_action", "TEXT NULL"),
        ("escalation_route", "TEXT NULL"),
        ("residual_risk_consequence", "TEXT NULL"),
        ("breach_owner", "VARCHAR(255) NULL"),
        ("second_line_reviewer", "VARCHAR(255) NULL"),
        ("source_provenance", "TEXT NULL"),
        ("next_review_date", "DATE NULL"),
        # which fields of the minimum record are still missing, named explicitly so an
        # incomplete record is visible on its face rather than looking finished
        ("record_gaps", "TEXT NULL"),
    ],
    "breach_event": [
        # WAS ANYONE ACTUALLY TOLD? Without these the register could name who must act
        # while leaving no record of whether the message ever left the machine - and an
        # alerting feature that cannot answer that question is not alerting.
        ("notification_status",
         "ENUM('pending','queued','sent','failed','skipped') NOT NULL DEFAULT 'pending'"),
        ("notified_to", "TEXT NULL"),
        ("notified_at", "DATETIME NULL"),
        ("notification_detail", "TEXT NULL"),
        ("notification_attempts", "INT NOT NULL DEFAULT 0"),
    ],
    "indicator_observation": [
        # THE DENOMINATOR. Nearly every indicator here is a rate: "(count meeting the
        # criterion / total in-scope population) x 100". A statistical threshold computed
        # across periods assumes the population was comparable across them - and if the
        # in-scope population doubled because a new business unit was onboarded, it was not.
        # Without the denominator recorded, that break is invisible and the baseline is
        # quietly wrong. Optional, because the source data does not carry it yet; where it
        # IS recorded the engine checks it.
        ("population", "DECIMAL(18,4) NULL"),
        ("numerator", "DECIMAL(18,4) NULL"),
    ],
}


def existing_columns(conn, table):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = %s", (table,))
        # key case varies by MySQL version/config, so read whichever key came back
        return {list(r.values())[0].lower() for r in cur.fetchall()}


# A generated column that equals the indicator id while chosen=1 and is NULL otherwise.
# With a UNIQUE index on it, a second current threshold for one indicator becomes
# impossible at the DATABASE level - previously the rule lived only in application code
# (supersede_chosen), so any bug or race could produce the ambiguous state Stage 6 cannot
# interpret. NULLs are exempt from UNIQUE in MySQL, so unchosen rows are unaffected.
_CURRENT_GUARD = {
    "table": "threshold_proposal",
    "column": "current_indicator_id",
    "ddl": ("VARCHAR(30) AS (CASE WHEN chosen = 1 THEN indicator_id ELSE NULL END) "
            "STORED"),
    "index": "uq_one_current_threshold_per_indicator",
}


def _index_exists(conn, table, index_name):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM information_schema.statistics "
            "WHERE table_schema = DATABASE() AND table_name = %s AND index_name = %s",
            (table, index_name))
        return (cur.fetchone() or {}).get("n", 0) > 0


def _add_current_guard(conn, w):
    """Add the generated column + unique index if they are missing."""
    guard = _CURRENT_GUARD
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE %s", (guard["table"],))
        if not cur.fetchone():
            return []
    added = []
    if guard["column"].lower() not in existing_columns(conn, guard["table"]):
        # a pre-existing duplicate would make the index creation fail, so clear any
        # ambiguity first, keeping the most recently chosen row per indicator
        _resolve_existing_duplicates(conn, w)
        with conn.cursor() as cur:
            cur.execute(f"ALTER TABLE `{guard['table']}` "
                        f"ADD COLUMN `{guard['column']}` {guard['ddl']}")
        conn.commit()
        added.append((guard["table"], guard["column"]))
        w(f"  {guard['table']}: added {guard['column']} (generated)\n")
    if not _index_exists(conn, guard["table"], guard["index"]):
        with conn.cursor() as cur:
            cur.execute(f"ALTER TABLE `{guard['table']}` "
                        f"ADD UNIQUE KEY `{guard['index']}` (`{guard['column']}`)")
        conn.commit()
        added.append((guard["table"], guard["index"]))
        w(f"  {guard['table']}: added UNIQUE {guard['index']} - a second current "
          f"threshold per indicator is now impossible\n")
    return added


def _resolve_existing_duplicates(conn, w):
    """Keep the newest chosen row per indicator, un-choose older ones."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT indicator_id, COUNT(*) AS n FROM threshold_proposal "
            "WHERE chosen = 1 GROUP BY indicator_id HAVING n > 1")
        dupes = [r["indicator_id"] for r in cur.fetchall()]
        for indicator_id in dupes:
            cur.execute(
                "UPDATE threshold_proposal SET chosen = 0, "
                "  blocked_reason = CONCAT(COALESCE(blocked_reason,''), "
                "    '\\n[superseded] older duplicate cleared when the uniqueness "
                "constraint was added') "
                "WHERE chosen = 1 AND indicator_id = %s AND proposal_id <> ("
                "  SELECT proposal_id FROM (SELECT proposal_id FROM threshold_proposal "
                "    WHERE chosen = 1 AND indicator_id = %s "
                "    ORDER BY chosen_at DESC, created_at DESC LIMIT 1) AS newest)",
                (indicator_id, indicator_id))
            w(f"  cleared an older duplicate current threshold for {indicator_id}\n")
    conn.commit()


# CHECK constraints for threshold_proposal_condition. A fresh install gets these from
# 06_stage4_schema.sql; this adds them to a database created before they existed.
#
# Each one is paired with the query that finds rows already violating it. MySQL refuses to
# add a CHECK that existing data breaks, so a blind ALTER would abort the whole migration on
# a database with one bad legacy row - and the operator would be left with a half-migrated
# schema and an error about a constraint name. Instead each is pre-checked: violations are
# REPORTED with their proposal ids and the constraint is skipped, so `setup` stays safe to
# re-run and the fix is a data fix the operator can actually act on.
_CONDITION_CHECKS = [
    ("ck_tpc_between_has_both_ends",
     "operator <> 'between' OR value_high IS NOT NULL",
     "a 'between' condition with no upper bound - Stage 6 cannot decide the band"),
    ("ck_tpc_percent_range",
     "unit <> 'percent' OR ("
     "  (value_low  IS NULL OR (value_low  >= 0 AND value_low  <= 100)) AND"
     "  (value_high IS NULL OR (value_high >= 0 AND value_high <= 100)))",
     "a percentage outside 0-100"),
    ("ck_tpc_condition_is_usable",
     "(operator IS NOT NULL AND value_low IS NOT NULL) OR qualitative_note IS NOT NULL",
     "a condition with neither a comparison nor explanatory text"),
]


def _constraint_exists(conn, table, name):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM information_schema.table_constraints "
            "WHERE table_schema = DATABASE() AND table_name = %s AND constraint_name = %s",
            (table, name))
        return (cur.fetchone() or {}).get("n", 0) > 0


def _supports_check_constraints(conn):
    """MySQL only ENFORCES CHECK from 8.0.16. Older versions accept the DDL and ignore it,
    which would report a guarantee that is not actually there."""
    with conn.cursor() as cur:
        cur.execute("SELECT VERSION() AS v")
        raw = (cur.fetchone() or {}).get("v", "") or ""
    try:
        major, minor, patch = (int(p) for p in raw.split("-")[0].split(".")[:3])
    except (ValueError, TypeError):
        return False, raw
    return (major, minor, patch) >= (8, 0, 16), raw


def _add_condition_checks(conn, w):
    table = "threshold_proposal_condition"
    with conn.cursor() as cur:
        cur.execute("SHOW TABLES LIKE %s", (table,))
        if not cur.fetchone():
            return []

    supported, version = _supports_check_constraints(conn)
    if not supported:
        w(f"  {table}: MySQL {version} does not enforce CHECK constraints (needs 8.0.16+) "
          f"- skipped. validate.py still checks all of this in application code.\n")
        return []

    added = []
    for name, expression, description in _CONDITION_CHECKS:
        if _constraint_exists(conn, table, name):
            continue
        with conn.cursor() as cur:
            cur.execute(f"SELECT proposal_id, band, condition_seq FROM `{table}` "
                        f"WHERE NOT ({expression}) LIMIT 5")
            offenders = cur.fetchall()
        if offenders:
            listed = ", ".join(f"{r['proposal_id']}/{r['band']}#{r['condition_seq']}"
                               for r in offenders)
            w(f"  {table}: NOT adding {name} - existing row(s) already violate it "
              f"({description}): {listed}. Fix or delete those rows, then run setup again.\n")
            continue
        with conn.cursor() as cur:
            cur.execute(f"ALTER TABLE `{table}` ADD CONSTRAINT `{name}` "
                        f"CHECK ({expression})")
        conn.commit()
        added.append((table, name))
        w(f"  {table}: added CHECK {name} - {description} can no longer be stored\n")
    return added


def migrate(conn, verbose=True):
    """Add any missing columns and constraints. Returns the list of things added."""
    w = sys.stdout.write if verbose else (lambda _s: None)
    added = []
    for table, columns in ADDITIONS.items():
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES LIKE %s", (table,))
            if not cur.fetchone():
                continue                      # table not created yet; schema file will do it
        have = existing_columns(conn, table)
        missing = [(name, ddl) for name, ddl in columns if name.lower() not in have]
        if not missing:
            continue
        clause = ", ".join(f"ADD COLUMN `{name}` {ddl}" for name, ddl in missing)
        with conn.cursor() as cur:
            cur.execute(f"ALTER TABLE `{table}` {clause}")
        conn.commit()
        for name, _ in missing:
            added.append((table, name))
        w(f"  {table}: added {', '.join(n for n, _ in missing)}\n")

    added += _add_current_guard(conn, w)
    added += _add_condition_checks(conn, w)

    if not added:
        w("  schema already up to date\n")
    return added
