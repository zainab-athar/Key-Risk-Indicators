"""Export every table to CSV and print a stats bundle for the build report.

Everything is inside main() deliberately. This module used to run its whole body at
import time, which meant merely importing it - as any tooling that walks the package
does - silently overwrote every file in exports/ and blew up if the database was down.

  python -m stage0_data.export_data
"""
import csv
import os
import sys

from core.db import connect

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "exports")

TABLES = ["indicator", "risk", "taxonomy", "risk_indicator_map", "threshold_rule",
          "indicator_department", "indicator_control", "indicator_risk_theme",
          "risk_department", "risk_control"]

STATS = [
    ("indicator.type",
     "SELECT indicator_type,COUNT(*) FROM indicator GROUP BY 1 ORDER BY 2 DESC"),
    ("indicator.threshold_basis",
     "SELECT COALESCE(threshold_basis,'(null)'),COUNT(*) FROM indicator GROUP BY 1 ORDER BY 2 DESC"),
    ("indicator.unit",
     "SELECT COALESCE(unit,'(null)'),COUNT(*) FROM indicator GROUP BY 1 ORDER BY 2 DESC"),
    ("indicator.frequency",
     "SELECT frequency,COUNT(*) FROM indicator GROUP BY 1 ORDER BY 2 DESC"),
    ("indicator.status", "SELECT status,COUNT(*) FROM indicator GROUP BY 1"),
    ("risk.residual_band",
     "SELECT residual_band,COUNT(*) FROM risk GROUP BY 1 ORDER BY 2 DESC"),
    ("risk.l1_domain", "SELECT l1_domain,COUNT(*) FROM risk GROUP BY 1 ORDER BY 2 DESC"),
    ("taxonomy.level", "SELECT level,COUNT(*) FROM taxonomy GROUP BY 1"),
    ("threshold_rule.confidence",
     "SELECT parse_confidence,COUNT(*) FROM threshold_rule GROUP BY 1"),
    ("threshold_rule.band",
     "SELECT COALESCE(band,'(null)'),COUNT(*) FROM threshold_rule GROUP BY 1"),
    ("threshold_rule.operator",
     "SELECT COALESCE(operator,'(none)'),COUNT(*) FROM threshold_rule GROUP BY 1"),
    ("threshold_rule.unit",
     "SELECT COALESCE(unit,'(none)'),COUNT(*) FROM threshold_rule GROUP BY 1"),
]

SCALARS = [
    ("risks_with_indicator",
     "SELECT COUNT(DISTINCT risk_id) FROM risk_indicator_map WHERE risk_exists=TRUE"),
    ("risks_without_indicator",
     "SELECT COUNT(*) FROM risk r WHERE NOT EXISTS "
     "(SELECT 1 FROM risk_indicator_map m WHERE m.risk_id=r.risk_id)"),
    ("indicators_low_conf",
     "SELECT COUNT(DISTINCT indicator_id) FROM threshold_rule WHERE parse_confidence='low'"),
]


def export_tables(conn, out_dir=OUT):
    os.makedirs(out_dir, exist_ok=True)
    w = sys.stdout.write
    w("=== EXPORTS ===\n")
    with conn.cursor() as cur:
        for table in TABLES:
            cur.execute(f"SELECT * FROM `{table}`")
            rows = cur.fetchall()
            cols = [d[0] for d in cur.description]
            path = os.path.join(out_dir, f"{table}.csv")
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                writer = csv.writer(fh)
                writer.writerow(cols)
                # DictCursor gives dicts; write them back in column order
                writer.writerows([[r[c] for c in cols] for r in rows])
            w(f"  {table}.csv  ({len(rows)} rows)\n")


def print_stats(conn):
    w = sys.stdout.write
    w("\n=== STATS ===\n")
    with conn.cursor() as cur:
        for label, query in STATS:
            cur.execute(query)
            # each row is a dict of {col: value}; first col is the label, second the count
            pairs = {}
            for row in cur.fetchall():
                values = list(row.values())
                pairs[values[0]] = values[1]
            w(f"{label}: {pairs}\n")
        for label, query in SCALARS:
            cur.execute(query)
            w(f"{label}: {list(cur.fetchone().values())[0]}\n")


def main():
    conn = connect()
    try:
        export_tables(conn)
        print_stats(conn)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
