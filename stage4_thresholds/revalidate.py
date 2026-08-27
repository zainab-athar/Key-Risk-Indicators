"""Re-test every recorded threshold against the CURRENT rules.

    python main.py revalidate            # report only, changes nothing
    python main.py revalidate --apply    # un-choose the ones that now fail, with a reason

WHY THIS HAS TO EXIST. When a validation rule is corrected, thresholds already recorded
under the old rule do not correct themselves. They keep being the current threshold, keep
appearing in the tracking table, and keep being the number somebody would defend to a
committee - while the system now knows they are wrong. A governance tool that tightens its
own rules and leaves the old output standing is worse than one that never tightened them,
because it now disagrees with itself and says nothing about it.

WHAT IT DOES NOT DO. It never deletes or edits a recorded proposal. A threshold that now
fails is UN-CHOSEN - it stops being current - and the reason is appended to its record. The
row stays, because "this was the threshold between these dates and here is why it stopped
being one" is the whole point of keeping a history. Superseding is a governance event; a
silent overwrite is a cover-up.
"""
from __future__ import annotations

import datetime as dt
import sys

from core import db as dbmod
from stage4_thresholds import binding, record as record_mod, store, validate


def revalidate_all(conn, apply=False, w=None):
    """Re-run validation on every CHOSEN proposal. Returns a list of result dicts."""
    w = w or (lambda _s: None)
    results = []

    for proposal in store.get_proposals(conn):
        if not proposal.get("chosen"):
            continue
        indicator_id = proposal["indicator_id"]
        indicator = dbmod.get_indicator_full(conn, indicator_id)
        if indicator is None:
            continue
        rules = indicator.get("threshold_rules") or []

        # Re-derive the CLASSIFICATION under today's rules. The stored zero_tolerance flag
        # was written by the OLD detector, so trusting it would re-apply the very defect
        # this sweep exists to find.
        is_zt, zt_evidence, zt_scope = binding.detect_zero_tolerance(indicator, rules)
        candidate = (not is_zt) and binding.zero_tolerance_candidate(zt_evidence)

        probe = dict(proposal)
        probe["zero_tolerance"] = 1 if is_zt else 0
        probe["zero_tolerance_scope"] = zt_scope
        probe["zero_tolerance_evidence"] = zt_evidence
        probe["zero_tolerance_candidate"] = 1 if candidate else 0
        record_mod.populate(probe, indicator)

        status, findings = validate.check(probe, proposal["conditions"], indicator)
        was = proposal.get("validation_status")
        changed = status != was
        fails = [m for sev, m in findings if sev == validate.FAIL]

        # A THRESHOLD WHOSE STATED BASIS HAS BEEN WITHDRAWN.
        #
        # The proposal was recorded on the zero-tolerance route, so its bands, its trace and
        # every report about it assert that one confirmed event is Red. The classification
        # behind that assertion no longer holds. Declassifying it is not enough: the record
        # still SAYS zero tolerance, and the bands were shaped by that route - here, kept
        # verbatim including an amber band that tolerates one event, which is precisely what
        # the zero-tolerance rule forbids. A record that states a basis the system has
        # withdrawn cannot stand as current, so this is a FAIL rather than a note.
        if proposal.get("route") == "zero_tolerance" and not is_zt:
            detail = ("nominated but unconfirmed - an owner must rule"
                      if candidate else "not a zero-tolerance indicator at all")
            fails.append(
                "STATED BASIS WITHDRAWN: this threshold was recorded on the ZERO-TOLERANCE "
                "route, but under the current rules the indicator is " + detail + ". The "
                "bands were adopted on that basis and were never re-derived, so the record "
                "asserts a classification the system no longer supports. Re-derive it on "
                "its correct route, or have an owner confirm the zero-tolerance "
                "classification and then re-derive so that one confirmed event is Red.")
            status = "failed"
            findings = list(findings) + [(validate.FAIL, fails[-1])]

        results.append({
            "proposal_id": proposal["proposal_id"],
            "indicator_id": indicator_id,
            "route_recorded": proposal.get("route"),
            "zero_tolerance_recorded": bool(proposal.get("zero_tolerance")),
            "zero_tolerance_now": is_zt,
            "zero_tolerance_candidate_now": bool(candidate),
            "status_before": was,
            "status_now": status,
            "changed": changed,
            "now_fails": bool(fails),
            "failures": fails,
            "findings": findings,
            "record_gaps": probe.get("record_gaps"),
            "record_frequency": proposal.get("record_frequency"),
        })

    if apply:
        _apply(conn, [r for r in results if r["now_fails"]], w)
        _backfill_records(conn, [r for r in results if not r["now_fails"]], w)
    return results


def _backfill_records(conn, keeping, w):
    """Write the minimum record onto thresholds recorded before those fields existed.

    Without this they hold NULLs, and a NULL `record_gaps` reads as "no gaps" - a threshold
    with no breach action at all would present itself as a complete record. Filling from the
    indicator, then naming what is still missing, is the difference between an incomplete
    record and one that lies about being complete.
    """
    if not keeping:
        return
    filled = 0
    try:
        with conn.cursor() as cur:
            for r in keeping:
                indicator = dbmod.get_indicator_full(conn, r["indicator_id"])
                if indicator is None:
                    continue
                probe = {"route": r["route_recorded"], "conditions": [],
                         "record_frequency": r.get("record_frequency"),
                         "blocked_reason": None,
                         "zero_tolerance_evidence": None}
                record_mod.populate(probe, indicator)
                cur.execute(
                    "UPDATE threshold_proposal SET "
                    "  breach_action = COALESCE(breach_action, %s), "
                    "  escalation_route = COALESCE(escalation_route, %s), "
                    "  breach_owner = COALESCE(breach_owner, %s), "
                    "  source_provenance = COALESCE(source_provenance, %s), "
                    "  next_review_date = COALESCE(next_review_date, %s), "
                    "  record_gaps = %s "
                    "WHERE proposal_id = %s",
                    (probe.get("breach_action"), probe.get("escalation_route"),
                     probe.get("breach_owner"), probe.get("source_provenance"),
                     probe.get("next_review_date"), probe.get("record_gaps"),
                     r["proposal_id"]))
                filled += 1
        conn.commit()
        if filled:
            w(f"  filled the minimum record on {filled} threshold(s) recorded before those "
              f"fields existed\n")
    except Exception:
        conn.rollback()
        raise


def _apply(conn, failing, w):
    """Un-choose each now-failing threshold and append why. One transaction."""
    if not failing:
        return
    stamp = dt.date.today().isoformat()
    try:
        with conn.cursor() as cur:
            for r in failing:
                reason = (
                    f"[{stamp}] SUPERSEDED BY REVALIDATION: re-tested against the current "
                    f"rules and now FAILS. " + " ".join(r["failures"])[:600]
                    + " The threshold has been un-chosen so it is no longer presented as "
                      "current. This row is kept as the record of what was in force until "
                      "now. A replacement must be derived and chosen deliberately.")
                cur.execute(
                    "UPDATE threshold_proposal "
                    "SET chosen = 0, status = 'blocked', "
                    "    validation_status = %s, "
                    "    blocked_reason = CONCAT(COALESCE(blocked_reason, ''), %s) "
                    "WHERE proposal_id = %s",
                    ("failed", "\n" + reason, r["proposal_id"]))
                w(f"  un-chose {r['proposal_id']} ({r['indicator_id']})\n")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    apply = "--apply" in argv
    w = sys.stdout.write

    conn = dbmod.connect()
    try:
        w("\n" + "=" * 76 + "\n")
        w("  REVALIDATION - re-testing every current threshold against today's rules\n")
        w("=" * 76 + "\n")
        if not apply:
            w("  REPORT ONLY. Nothing will be changed. Add --apply to act on the result.\n\n")

        results = revalidate_all(conn, apply=apply, w=w)
        if not results:
            w("  No chosen thresholds to re-test.\n")
            return 0

        failing = [r for r in results if r["now_fails"]]
        reclass = [r for r in results
                   if r["zero_tolerance_recorded"] != r["zero_tolerance_now"]]

        w(f"  {len(results)} current threshold(s) re-tested\n")
        w(f"  {len(failing)} now FAIL under the current rules\n")
        w(f"  {len(reclass)} had their zero-tolerance classification change\n\n")

        for r in results:
            flag = "FAILS NOW" if r["now_fails"] else ("changed" if r["changed"] else "ok")
            w(f"  {r['proposal_id']:<18} {r['indicator_id']:<14} "
              f"{r['status_before'] or '-':<9} -> {r['status_now']:<9} {flag}\n")
            if r["zero_tolerance_recorded"] != r["zero_tolerance_now"]:
                w(f"      zero tolerance: recorded as "
                  f"{r['zero_tolerance_recorded']}, now {r['zero_tolerance_now']}"
                  + ("  (nominated, awaiting an owner decision)"
                     if r["zero_tolerance_candidate_now"] else "") + "\n")
            for msg in r["failures"]:
                w(f"      [FAIL] {msg[:150]}\n")

        if failing and not apply:
            w("\n  These thresholds are still being presented as current while the system\n"
              "  knows they are wrong. Run with --apply to un-choose them (the rows are\n"
              "  kept, with the reason appended).\n")
        elif failing and apply:
            w(f"\n  {len(failing)} threshold(s) un-chosen. Each row is retained with the\n"
              "  reason recorded. Derive replacements with:  python main.py thresholds\n")
        else:
            w("\n  Every current threshold still passes.\n")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
