"""Run a .sql file against the kri_system MySQL DB.

Connection settings come from core.config, which loads .env - so this works in a fresh
shell without exporting anything. It previously read os.environ directly and raised
KeyError: 'KRI_DB_PASS' even when a valid .env sat beside it, because nothing had read it.

  python -m stage0_data.run_sql stage0_data/01_schema.sql
  python main.py init-db                     (runs this as its first step)
"""
import os
import re
import sys

import pymysql

from core.config import db_settings


def connect(with_db=False):
    """Connect WITHOUT selecting a database by default.

    01_schema.sql has to CREATE DATABASE before it can USE it, so the connection cannot
    assume the database already exists.
    """
    s = db_settings()
    kwargs = dict(host=s.host, port=s.port, user=s.user, password=s.password,
                  charset="utf8mb4")
    if with_db:
        kwargs["database"] = s.database
    return pymysql.connect(**kwargs)


_DEFAULT_DB_IN_SQL = "kri_system"


def retarget_database(sql_text, database):
    """Point `CREATE DATABASE` / `USE` at the CONFIGURED database name.

    The .sql files hardcode `kri_system`, so setting KRI_DB_NAME to anything else used to
    be silently ignored for schema creation: the library went to the configured database
    (the Python loaders honour the setting) while the review and threshold tables were
    created in `kri_system`. Half the schema in the wrong place, with no error.

    Only the database-name statements are rewritten - table and column names that happen
    to contain the word are untouched.
    """
    if not database or database == _DEFAULT_DB_IN_SQL:
        return sql_text
    # the trailing (?![\w$]) matters: without it, a target named `kri_system_archive`
    # matches the `kri_system` prefix and leaves `_archive` dangling after the
    # substitution, producing invalid SQL
    pattern = re.compile(
        rf"\b(CREATE\s+DATABASE(?:\s+IF\s+NOT\s+EXISTS)?|USE)\s+`?{_DEFAULT_DB_IN_SQL}`?"
        rf"(?![\w$])",
        re.IGNORECASE)
    return pattern.sub(lambda m: f"{m.group(1)} `{database}`", sql_text)


def split_statements(sql_text):
    """Strip line comments, then split on semicolons. DDL only (no stored procs)."""
    lines = []
    for line in sql_text.splitlines():
        # drop full-line and trailing '--' comments (our DDL has no '--' inside literals)
        stripped = re.sub(r"--.*$", "", line)
        lines.append(stripped)
    cleaned = "\n".join(lines)
    return [s.strip() for s in cleaned.split(";") if s.strip()]


def main(path):
    database = db_settings().database
    with open(path, encoding="utf-8") as f:
        sql_text = retarget_database(f.read(), database)
    stmts = split_statements(sql_text)
    conn = connect(with_db=False)
    cur = conn.cursor()
    n = 0
    for s in stmts:
        cur.execute(s)
        n += 1
    conn.commit()
    conn.close()
    target = "" if database == _DEFAULT_DB_IN_SQL else f" into `{database}`"
    print(f"OK: executed {n} statements from {os.path.basename(path)}{target}")


if __name__ == "__main__":
    main(sys.argv[1])
