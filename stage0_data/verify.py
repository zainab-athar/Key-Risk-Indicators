"""Post-load verification + data-quality report for kri_system.

Run after loading to confirm the counts match the source and to re-print the known
data-quality findings.

  python -m stage0_data.verify

Three deliberate choices:
  * everything is inside main() - this module used to execute on import, so merely
    importing it opened a database connection and printed a full report;
  * it uses its own plain (tuple) cursor rather than core.db, whose DictCursor would
    change the shape of every row this report reads;
  * IT EXITS NON-ZERO when something is actually wrong. This is the gate between "the
    workbook was loaded" and "the library is trustworthy", and a verifier that always
    returns success cannot gate anything - a half-loaded table would print its mismatch
    into a scrollback nobody reads and the pipeline would carry on. Two conditions fail:
    a row count that does not match the source workbook, and a `*_confirmed` flag set
    TRUE while every one of those values is still an unconfirmed AI-suggested placeholder.
    The second matters because a confirmed flag is what makes Stage 4 treat a threshold
    basis as a real mandate and stop calculating.
"""
import sys

import pymysql

from core.config import db_settings


def main():
    s = db_settings()
    conn = pymysql.connect(host=s.host, port=s.port, user=s.user, password=s.password,
                           database=s.database, charset="utf8mb4")
    cur = conn.cursor()
    w = sys.stdout.write
    problems = []

    def one(q, *a):
        cur.execute(q, a)
        return cur.fetchone()[0]

    def rows(q, *a):
        cur.execute(q, a)
        return cur.fetchall()

    try:
        w("=== ROW COUNTS ===\n")
        expected = {"taxonomy": 207, "risk": 201, "indicator": 80, "risk_indicator_map": 251}
        for t in ["taxonomy", "risk", "indicator", "risk_indicator_map", "threshold_rule",
                  "indicator_department", "indicator_control", "indicator_risk_theme",
                  "risk_department", "risk_control"]:
            n = one(f"SELECT COUNT(*) FROM {t}")
            exp = expected.get(t)
            flag = "" if exp is None else (" OK" if n == exp else f"  <-- EXPECTED {exp}")
            w(f"  {t:24s} {n}{flag}\n")
            if exp is not None and n != exp:
                problems.append(f"{t} has {n} row(s), the source workbook has {exp}")

        w("\n=== INDICATOR TYPE MIX ===\n")
        for typ, n in rows("SELECT indicator_type, COUNT(*) FROM indicator "
                           "GROUP BY indicator_type ORDER BY 2 DESC"):
            w(f"  {typ}: {n}\n")

        w("\n=== PLACEHOLDER CONFIRMATION (should all be 0 confirmed) ===\n")
        # Every data_owner, data_source and threshold_basis in the source workbook is an
        # AI-suggested placeholder that no owner has signed off (Stage 0 finding 6.5). A
        # TRUE here means something set a confirmation flag without a human doing the
        # confirming - and threshold_basis_confirmed in particular is what stops Stage 4
        # calculating and makes it adopt the figure as a mandate instead.
        for column in ("data_owner_confirmed", "data_source_confirmed",
                       "threshold_basis_confirmed"):
            n = one(f"SELECT COUNT(*) FROM indicator WHERE {column}")
            w(f"  {column}=TRUE: {n}\n")
            if n:
                problems.append(
                    f"{n} indicator(s) have {column}=TRUE, but every one of these values is "
                    f"still an unconfirmed placeholder - nothing should have set it")

        w("\n=== THRESHOLD PARSE QUALITY ===\n")
        w("  total threshold_rule rows: %d\n" % one("SELECT COUNT(*) FROM threshold_rule"))
        for conf, n in rows("SELECT parse_confidence, COUNT(*) FROM threshold_rule "
                            "GROUP BY parse_confidence"):
            w(f"  parse_confidence={conf}: {n}\n")
        w("  indicators with >=1 low-confidence rule (human review queue): %d of 80\n"
          % one("SELECT COUNT(DISTINCT indicator_id) FROM threshold_rule "
                "WHERE parse_confidence='low'"))
        w("  indicators with NO parsed rules at all: %d\n"
          % one("SELECT COUNT(*) FROM indicator i WHERE NOT EXISTS "
                "(SELECT 1 FROM threshold_rule t WHERE t.indicator_id=i.indicator_id)"))
        w("  operator distribution: %s\n"
          % dict(rows("SELECT COALESCE(operator,'(none)'), COUNT(*) FROM threshold_rule "
                      "GROUP BY operator")))
        w("  unit distribution: %s\n"
          % dict(rows("SELECT COALESCE(unit,'(none)'), COUNT(*) FROM threshold_rule "
                      "GROUP BY unit")))

        w("\n=== REFERENTIAL INTEGRITY ===\n")
        w("  map rows with risk_exists=FALSE (orphans): %d\n"
          % one("SELECT COUNT(*) FROM risk_indicator_map WHERE risk_exists=FALSE"))
        for r in rows("SELECT map_id, risk_id, indicator_id, risk_title "
                      "FROM risk_indicator_map WHERE risk_exists=FALSE"):
            w(f"     -> {r[0]} | risk={r[1]} | indicator={r[2]} | title={r[3]}\n")
        w("  map indicator_ids not in indicator table: %d\n"
          % one("SELECT COUNT(*) FROM risk_indicator_map m LEFT JOIN indicator i "
                "ON m.indicator_id=i.indicator_id WHERE i.indicator_id IS NULL"))

        w("\n=== TAXONOMY DUPLICATE CODES (data-quality finding for task 1.5) ===\n")
        dups = rows("SELECT taxonomy_id, COUNT(*) c FROM taxonomy GROUP BY taxonomy_id "
                    "HAVING c>1 ORDER BY taxonomy_id")
        w("  duplicated taxonomy_id codes: %d (rows kept, not merged)\n" % len(dups))
        for code, c in dups:
            w(f"     -> {code} x{c}\n")

        w("\n=== SAMPLE: one fully-parsed compound threshold (IAM-KRI-003) ===\n")
        for r in rows("SELECT band, condition_seq, operator, value_low, value_high, unit, "
                      "join_to_next, parse_confidence, metric_label FROM threshold_rule "
                      "WHERE indicator_id='IAM-KRI-003' ORDER BY band, condition_seq"):
            w(f"  [{r[0]}] #{r[1]} {r[2]} {r[3]}"
              + (f"..{r[4]}" if r[4] is not None else "")
              + f" {r[5]} join={r[6]} conf={r[7]} :: {r[8]}\n")
    finally:
        conn.close()

    # The findings printed above - duplicate taxonomy codes, orphan map rows,
    # low-confidence parses - are KNOWN and documented, so they are reported but do not
    # fail. Only the two conditions that mean the load itself is untrustworthy do.
    w("\n=== VERDICT ===\n")
    if problems:
        for problem in problems:
            w(f"  [FAIL] {problem}\n")
        w(f"  {len(problems)} problem(s). The library is NOT safe to run the pipeline "
          f"against - reload it before going further.\n")
        return 1
    w("  [OK] Row counts match the source workbook and no placeholder is marked "
      "confirmed.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
