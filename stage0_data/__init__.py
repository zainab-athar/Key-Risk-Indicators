"""Stage 0 - Data Foundation: the source spreadsheets loaded into MySQL.

Run once (or again whenever the source spreadsheets change). Everything downstream
only ever reads what this stage writes.

  01_schema.sql       creates the 10 library tables
  load_data.py        loads the 4 source sheets, parsing thresholds on the way in
  threshold_parser.py threshold text -> structured green/amber/red rules
  verify.py           row-count checks + data-quality report
  export_data.py      dumps every table to exports/*.csv for inspection
  run_sql.py          runs a .sql file against the database

The .py files were renamed from their old numeric names (02_load_data.py etc) because
a module name cannot begin with a digit and main.py needs to import them. The .sql
files keep their numeric prefixes, which still convey run order.
"""
