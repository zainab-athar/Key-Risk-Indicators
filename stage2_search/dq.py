"""Data-quality checks over the indicator library.

Currently one check, and it matters more than its size suggests:

INDICATOR TYPE AUTHORITY RULE
-----------------------------
An indicator_id looks like <DEPT>-<SEG>-<NNN>, e.g. IAM-RAI-020. The middle
segment LOOKS like a type declaration. It is not one - it is a serial-number
namespace inherited from the source spreadsheets, and in this library it
disagrees with the real type in 43 of 80 rows (every KCI carries "-KRI-", and
none of the six "-RAI-" ids is actually an RAI).

The rule, applied everywhere in this agent:
    the `indicator_type` COLUMN is authoritative.
    the id's middle segment is a serial namespace and carries NO type meaning.

The agent has always read the column (never the id), so its rankings were never
affected. What was missing was saying so out loud, and giving reviewers the list
of conflicts. Both are here.

Deliberately NOT done: renaming the 43 ids to agree with their type. Those ids
are referenced by risk_indicator_map (251 links), indicator_control,
threshold_rule and SME-facing documents already circulated; a rename is a
cascading change that has to be planned, not a side effect of a report. This
report is the input to that decision if it is ever taken.

Run:  python main.py dq
"""
import csv
import os
import sys

from core import db as dbmod

TYPE_AUTHORITY_NOTE = (
    "Indicator TYPE is taken from the indicator_type column, which is authoritative. "
    "The middle segment of an indicator_id (e.g. the 'RAI' in IAM-RAI-020) is a "
    "serial-number namespace from the source data and carries no type meaning; "
    "where the two disagree the column wins."
)

VALID_SEGMENTS = ("KRI", "KCI", "RAI")

# Marker for an indicator whose authoritative type column is empty. Reported alongside the
# mismatches but never counted as one.
MISSING_TYPE = "(not set)"

OUT_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                       "exports", "dq_indicator_type_conflicts.csv")


def id_segment(indicator_id):
    """The middle segment of an indicator id, or None if the id isn't in that shape."""
    parts = (indicator_id or "").split("-")
    if len(parts) < 3:
        return None
    seg = parts[1].upper()
    return seg if seg in VALID_SEGMENTS else None


def normalise_type(indicator_type):
    """The type as a comparable token. None when there is no type recorded at all.

    Stripped as well as upper-cased: a stray space from a spreadsheet import made ' KRI '
    compare unequal to 'KRI' and put a perfectly consistent indicator into the conflict
    report. This report is circulated for review, so a false entry costs someone real time.
    """
    token = (indicator_type or "").strip().upper()
    return token or None


def has_type_conflict(indicator_id, indicator_type):
    """True when the id's segment implies a type and that type is not the real one.

    Two cases are deliberately NOT conflicts:
      * an id whose segment isn't a recognised type marker - there is nothing to disagree
        with;
      * a MISSING indicator_type. That is a real data defect, but it is a different one -
        the column is empty rather than contradicted - and folding it in here would inflate
        the conflict count with rows that do not belong to this finding.
        `find_type_conflicts` reports those separately so they cannot be lost.
    """
    seg = id_segment(indicator_id)
    actual = normalise_type(indicator_type)
    return seg is not None and actual is not None and seg != actual


def find_type_conflicts(conn):
    """Every indicator whose id segment contradicts its authoritative type.

    An indicator with NO type recorded is appended too, marked as such rather than as a
    mismatch - it cannot be resolved by "the column wins" when the column is empty, and it
    must not disappear just because it does not fit the headline finding.
    """
    conflicts = []
    for row in dbmod.get_indicator_catalog(conn):
        iid, itype = row["indicator_id"], row["indicator_type"]
        if has_type_conflict(iid, itype):
            conflicts.append({
                "indicator_id": iid,
                "id_segment_implies": id_segment(iid),
                "authoritative_type": normalise_type(itype),
                "name": row["name"],
                "departments": row.get("departments") or "",
                "resolution": (f"Treat as {normalise_type(itype)}. Id segment is a serial "
                               f"namespace, not a type."),
            })
        elif normalise_type(itype) is None:
            conflicts.append({
                "indicator_id": iid,
                "id_segment_implies": id_segment(iid),
                "authoritative_type": MISSING_TYPE,
                "name": row["name"],
                "departments": row.get("departments") or "",
                "resolution": ("indicator_type is EMPTY - the authoritative column has no "
                               "value, so the type cannot be resolved from the data. The "
                               "owner must set it."),
            })
    return conflicts


def summarise(conflicts, total):
    """Counts for the report header, keyed by what the real type turned out to be."""
    by_actual = {}
    for c in conflicts:
        implies = c.get("id_segment_implies") or "(no segment)"
        actual = c.get("authoritative_type") or MISSING_TYPE
        key = (f"{implies} in id -> type column is EMPTY" if actual == MISSING_TYPE
               else f"{implies} in id -> actually {actual}")
        by_actual[key] = by_actual.get(key, 0) + 1
    return {
        "indicators_total": total,
        "conflicts": len(conflicts),
        "clean": total - len(conflicts),
        "breakdown": dict(sorted(by_actual.items(), key=lambda kv: -kv[1])),
    }


def write_csv(conflicts, path=OUT_CSV):
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cols = ["indicator_id", "id_segment_implies", "authoritative_type",
            "name", "departments", "resolution"]
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        writer.writeheader()
        writer.writerows(conflicts)
    return path


def main():
    conn = dbmod.connect()
    try:
        total = len(dbmod.get_indicator_catalog(conn))
        conflicts = find_type_conflicts(conn)
    finally:
        conn.close()

    stats = summarise(conflicts, total)
    w = sys.stdout.write
    w("\n" + "=" * 82 + "\n")
    w("DATA QUALITY - indicator id segment vs authoritative type\n")
    w("=" * 82 + "\n")
    w(TYPE_AUTHORITY_NOTE + "\n\n")
    w(f'Indicators checked : {stats["indicators_total"]}\n')
    w(f'Conflicts found    : {stats["conflicts"]}\n')
    w(f'No conflict        : {stats["clean"]}\n\n')
    for label, count in stats["breakdown"].items():
        w(f"  {count:>3}  {label}\n")

    if conflicts:
        w("\n" + f'{"ID":<15} {"ID SAYS":<8} {"REALLY":<7} NAME\n')
        w("-" * 82 + "\n")
        for c in conflicts:
            w(f'{c["indicator_id"]:<15} {c["id_segment_implies"]:<8} '
              f'{c["authoritative_type"]:<7} {c["name"][:46]}\n')

    path = write_csv(conflicts)
    w(f"\nSaved: {path}\n")
    w("No ids were changed. Renaming is a separate, planned change - see this module's docstring.\n")


if __name__ == "__main__":
    main()
