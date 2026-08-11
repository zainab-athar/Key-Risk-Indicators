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
    ],
}


def existing_columns(conn, table):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = %s", (table,))
        # key case varies by MySQL version/config, so read whichever key came back
        return {list(r.values())[0].lower() for r in cur.fetchall()}


def migrate(conn, verbose=True):
    """Add any missing columns. Returns the list of (table, column) added."""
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
    if not added:
        w("  schema already up to date\n")
    return added
