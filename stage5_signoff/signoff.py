"""Stage 5 - the gates a proposal must clear before it becomes an approved rule.

    python main.py signoff                  work through what is awaiting approval
    python main.py signoff --list           what is in force, and the history
    python main.py signoff --explain        the gates, and why each one exists

SIGN-OFF IS WHERE THE RECORD HAS TO BE COMPLETE, and that is the point of putting the
gates here rather than earlier. Stage 4 may legitimately produce a partial
recommendation - a threshold with no residual-risk consequence recorded is still a
useful thing to look at and argue about. But approving it makes it the rule, and a rule
whose breach consequence nobody wrote down cannot be defended to the committee that has
to act on it. So the missing fields are collected AT approval, which is also the natural
moment to ask for them.

WHAT THIS DELIBERATELY DOES NOT DO: it does not approve anything on its own, and there
is no auto-approve flag. Every gate below can be satisfied, and none of them can be
skipped by a switch.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from core import db as dbmod
from stage4_thresholds import record as record_mod, store as threshold_store
from stage5_signoff import store

W = 84

# Each gate: (code, description, why it exists). Printed by --explain, and every refusal
# names the gate it failed, so a refusal is actionable rather than a bare "no".
GATES = [
    ("chosen",
     "A human must have chosen this threshold in Stage 4",
     "Approving something nobody selected would make sign-off the first human act in "
     "the chain rather than the last."),
    ("validation",
     "Validation must not have failed",
     "A threshold the validator rejected - reversed bands, a diluted zero-tolerance "
     "rule, a percentage outside 0-100 - is wrong on its own terms. Approving it would "
     "put the bank's name to a figure the system itself refuses."),
    ("record",
     "The minimum recommendation record (NG-03) must be complete",
     "A rule whose breach action, escalation route, residual-risk consequence and "
     "provenance are unrecorded cannot be challenged, tested or audited - which is the "
     "standard the concept paper sets for a recommendation, let alone an approved rule."),
    ("classification",
     "No zero-tolerance classification may be left unresolved",
     "If an indicator might be zero-tolerance and nobody has ruled, then whether its "
     "amber band is legitimate or is dilution is an open question. Approving it settles "
     "that question by accident."),
    ("approver",
     "The approver must be named, and a self-approval must say why",
     "Setting a threshold and approving it are two different acts. One person may do "
     "both in a pilot, but never silently - the record has to show that no independent "
     "check took place."),
]


def check_gates(proposal, approver, self_approval_reason=None):
    """Returns (list of blocking reasons, list of warnings). Empty blockers = approvable."""
    blockers, warnings = [], []

    if not proposal.get("chosen"):
        blockers.append(
            "[chosen] This proposal was not chosen by a reviewer in Stage 4. Choose it "
            "first with 'python main.py thresholds'.")

    if proposal.get("validation_status") == "failed":
        blockers.append(
            "[validation] Validation FAILED for this threshold: "
            + str(proposal.get("validation_notes") or "no detail recorded")[:400])
    elif proposal.get("validation_status") == "warnings":
        warnings.append(
            "Validation passed with WARNINGS, which you are approving as read: "
            + str(proposal.get("validation_notes") or "")[:400])

    missing = record_mod.missing_fields(proposal)
    if missing:
        blockers.append(
            "[record] The minimum recommendation record is incomplete. Missing: "
            + "; ".join(label for _, label, _ in missing)
            + ". Supply these at approval - they are what makes the rule auditable.")

    if proposal.get("zero_tolerance_candidate"):
        blockers.append(
            "[classification] This indicator is an UNRESOLVED zero-tolerance candidate. "
            "An owner must rule and record the decision in the zero-tolerance catalogue "
            "before the threshold can be approved, because whether its amber band is a "
            "legitimate tier or is dilution depends on that decision.")

    if not (approver or "").strip():
        blockers.append("[approver] An approver must be named.")
    elif (proposal.get("chosen_by") or "").strip().lower() == approver.strip().lower():
        if not (self_approval_reason or "").strip():
            blockers.append(
                f"[approver] {approver} chose this threshold, so approving it is a "
                f"SELF-APPROVAL with no independent check. That is permitted in a pilot "
                f"but must be justified in writing - supply a reason.")
        else:
            warnings.append(
                f"SELF-APPROVAL: {approver} both chose and approved this threshold. "
                f"Reason given: {self_approval_reason}")

    return blockers, warnings


def approvable(conn):
    """Chosen thresholds that are not yet in force, newest first."""
    in_force_ids = {a["proposal_id"] for a in store.in_force(conn)}
    out = []
    for p in threshold_store.get_proposals(conn):
        if not p.get("chosen"):
            continue
        if p["proposal_id"] in in_force_ids:
            continue
        out.append(p)
    return out


def approve(conn, proposal, approver, note=None, self_approval_reason=None,
            effective_from=None, extra_record=None):
    """Approve one proposal. Raises ValueError listing every gate it failed.

    `extra_record` may carry the minimum-record fields the library cannot supply
    (residual-risk consequence, second-line reviewer). They are written onto the
    PROPOSAL, because they describe the threshold rather than the act of approving it -
    and the next report of that threshold must show them.
    """
    if extra_record:
        proposal = _write_record_fields(conn, proposal, extra_record) or proposal

    blockers, warnings = check_gates(proposal, approver, self_approval_reason)
    if blockers:
        raise ValueError("This threshold cannot be approved yet:\n  - "
                         + "\n  - ".join(blockers))

    approval_id = store.save_approval(conn, {
        "proposal_id": proposal["proposal_id"],
        "indicator_id": proposal["indicator_id"],
        "risk_id": proposal.get("risk_id"),
        "approved_by": approver,
        "approval_note": note,
        "self_approval_reason": self_approval_reason,
        "effective_from": effective_from or dt.date.today(),
    })
    return approval_id, warnings


def _write_record_fields(conn, proposal, extra):
    """Persist the minimum-record fields supplied at approval onto the proposal.

    Runs the supplied values through record.populate so the DERIVED fields are filled
    too. The recalibration date is computed from the recording frequency, and without
    this step it stayed NULL - so a threshold could satisfy every field a human can type
    and still be blocked on one the system was supposed to work out for itself.
    """
    allowed = {"residual_risk_consequence", "second_line_reviewer",
               "breach_action", "escalation_route", "breach_owner"}
    supplied = {k: v for k, v in (extra or {}).items() if k in allowed and v}

    merged = dict(proposal, **supplied)
    # The indicator is READ, not taken from the proposal dict. It used to be
    # `proposal.get("indicator") or {}` - a key nothing ever sets - so populate() ran
    # against an empty dict and could derive neither the breach action, the escalation
    # route, the owner nor the provenance. The approver then had to type fields the library
    # already held.
    indicator = merged.get("indicator") or dbmod.get_indicator_full(
        conn, merged["indicator_id"]) or {}
    record_mod.populate(merged, indicator)

    fields = dict(supplied)
    for derived in ("source_provenance", "next_review_date", "breach_action",
                    "escalation_route", "breach_owner"):
        if merged.get(derived) and not proposal.get(derived):
            fields[derived] = merged[derived]
    fields["record_gaps"] = merged.get("record_gaps")

    sets = ", ".join(f"{k} = %s" for k in fields)
    with conn.cursor() as cur:
        cur.execute(f"UPDATE threshold_proposal SET {sets} WHERE proposal_id = %s",
                    tuple(fields.values()) + (proposal["proposal_id"],))
    conn.commit()
    return merged


# ---------------------------------------------------------------- CLI
def _banner(text, char="="):
    return f"\n{char * W}\n{text}\n{char * W}\n"


def ask(prompt, default=None):
    try:
        raw = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        sys.stdout.write("\n")
        return default if default is not None else "quit"
    return raw or (default or "")


def cmd_explain(w):
    w(_banner("STAGE 5 - WHAT SIGN-OFF CHECKS, AND WHY"))
    w("Sign-off is what turns a PROPOSAL into an approved, effective-dated rule with a\n"
      "named approver. Before it existed, every threshold in the system was a proposal\n"
      "by the system's own account - so nothing could be the system of record.\n\n")
    w("Five gates. None can be skipped by a flag.\n\n")
    for i, (code, what, why) in enumerate(GATES, start=1):
        w(f"  {i}. {what}  [{code}]\n")
        for line in _wrap(why, 76):
            w(f"     {line}\n")
        w("\n")
    w("An approval SUPERSEDES the previous version rather than replacing it: the old row\n"
      "keeps its effective_from and gains an effective_to. That is what lets anyone ask\n"
      "'which threshold was in force on this date, and who approved it?' and get an\n"
      "answer - which is the whole reason for having a sign-off stage.\n")
    return 0


def _wrap(text, width):
    words, line, out = text.split(), "", []
    for word in words:
        if len(line) + len(word) + 1 > width:
            out.append(line)
            line = word
        else:
            line = (line + " " + word).strip()
    if line:
        out.append(line)
    return out


def cmd_list(w, conn):
    current = store.in_force(conn)
    w(_banner(f"THRESHOLDS IN FORCE ({len(current)})"))
    if not current:
        w("Nothing is in force yet. Every threshold is still a proposal.\n"
          "Approve one with:  python main.py signoff\n")
    else:
        w(f"{'APPROVAL':<18} {'INDICATOR':<14} {'v':<3} {'FROM':<12} {'APPROVED BY':<22} "
          f"ROUTE\n")
        w("-" * W + "\n")
        for a in current:
            w(f"{a['approval_id']:<18} {a['indicator_id']:<14} {a['version']:<3} "
              f"{str(a['effective_from']):<12} {(a['approved_by'] or '')[:20]:<22} "
              f"{a.get('route') or '-'}\n")
            if a.get("self_approval_reason"):
                w(f"{'':<18} SELF-APPROVED - {a['self_approval_reason'][:60]}\n")

    past = [a for a in store.history(conn) if a["status"] != "approved"]
    if past:
        w(f"\nSUPERSEDED AND WITHDRAWN ({len(past)}) - retained on purpose\n")
        w("-" * W + "\n")
        for a in past:
            span = f"{a['effective_from']} to {a['effective_to'] or 'open'}"
            w(f"{a['approval_id']:<18} {a['indicator_id']:<14} v{a['version']:<3} "
              f"{a['status']:<11} {span}\n")
            if a.get("withdrawn_reason"):
                w(f"{'':<18} {a['withdrawn_reason'][:70]}\n")

    waiting = approvable(conn)
    w(f"\nAWAITING APPROVAL ({len(waiting)})\n")
    w("-" * W + "\n")
    for p in waiting:
        blockers, _ = check_gates(p, "someone")
        state = "ready" if not blockers else f"{len(blockers)} gate(s) not met"
        w(f"{p['proposal_id']:<18} {p['indicator_id']:<14} "
          f"{p.get('validation_status') or '-':<10} {state}\n")
    return 0


def cmd_gaps(w, conn, indicator_id=None):
    """What is outstanding on every chosen threshold, and who can supply it.

    The point is to separate two things that looked identical in the sign-off refusal: the
    fields the system can derive for itself, and the fields only a person who owns the risk
    can answer. A report that lumps them together makes the second kind look like a bug.
    """
    waiting = approvable(conn)
    if indicator_id:
        waiting = [p for p in waiting if p["indicator_id"] == indicator_id.upper()]

    w(_banner("OUTSTANDING MINIMUM-RECORD FIELDS (NG-03)"))
    if not waiting:
        w("Nothing is awaiting approval.\n")
        return 0

    owner_only = {"residual_risk_consequence", "second_line_reviewer"}
    needs_owner, complete = [], []
    for p in waiting:
        missing = record_mod.missing_fields(p)
        if not missing:
            complete.append(p)
        else:
            needs_owner.append((p, missing))

    if complete:
        w("\nCOMPLETE - approvable now (%d):\n" % len(complete))
        for p in complete:
            w(f"  {p['proposal_id']}  {p['indicator_id']}\n")

    if needs_owner:
        w("\nINCOMPLETE (%d). Each line names the field and who can answer it:\n"
          % len(needs_owner))
        for p, missing in needs_owner:
            w(f"\n  {p['proposal_id']}  {p['indicator_id']}  "
              f"(route {p.get('route')}, recording "
              f"{p.get('record_frequency') or 'unset'})\n")
            for field, label, source in missing:
                who = "OWNER DECISION" if field in owner_only else "derivable"
                w(f"      [{who}] {label}\n")
                if field not in owner_only:
                    w(f"          source: {source} - run "
                      f"'python main.py revalidate' to fill it\n")
            supplyable = [f for f, _, _ in missing if f in owner_only]
            if supplyable:
                flags = ""
                if "residual_risk_consequence" in supplyable:
                    flags += ' \\\n        --residual-risk "<what a breach means for the ' \
                             'residual risk rating>"'
                if "second_line_reviewer" in supplyable:
                    flags += ' \\\n        --second-line "<name>"'
                w(f"      Supply them with:\n"
                  f"        python main.py signoff --supply-only "
                  f"--indicator {p['indicator_id']}{flags}\n")

    w("\nWHY THESE ARE NOT DEFAULTED. A residual-risk consequence states what a breach\n"
      "means for the bank's residual risk rating, and a second-line reviewer names the\n"
      "person who gave independent challenge. Neither exists anywhere in the source\n"
      "library, and inventing either would put fabricated governance content behind a\n"
      "named approval - a worse outcome than the threshold staying unapproved.\n")
    return 0


def cmd_supply(w, conn, indicator_id, extra):
    """Write the owner-supplied minimum-record fields onto a chosen threshold."""
    waiting = [p for p in approvable(conn)
               if p["indicator_id"] == indicator_id.upper()]
    if not waiting:
        w(f"No chosen threshold awaiting approval for {indicator_id.upper()}.\n"
          f"See what is waiting:  python main.py signoff --list\n")
        return 2
    p = waiting[0]
    merged = _write_record_fields(conn, p, extra)
    w(f"\n{p['proposal_id']}  {p['indicator_id']}\n")
    for field, value in sorted(extra.items()):
        w(f"  {field} = {value}\n")
    still = record_mod.missing_fields(merged)
    if still:
        w("\nStill incomplete. Missing: %s\n"
          % "; ".join(label for _, label, _ in still))
        return 0
    w("\nThe minimum record is now COMPLETE. Approve it with:\n"
      f"    python main.py signoff --indicator {p['indicator_id']} "
      f"--approver \"your name\"\n")
    return 0


def run(conn, approver=None, indicator_id=None, limit=None, extra_record=None):
    """Interactive: work through what is awaiting approval.

    `extra_record` pre-supplies the minimum-record fields the library cannot derive, so a
    named threshold can be completed and approved in one command.
    """
    w = sys.stdout.write
    waiting = approvable(conn)
    if indicator_id:
        waiting = [p for p in waiting if p["indicator_id"] == indicator_id.upper()]
    if limit:
        waiting = waiting[:limit]

    if not waiting:
        w("\nNothing is awaiting approval. Choose thresholds first with:\n"
          "  python main.py thresholds\n")
        return 0

    w(_banner("STAGE 5 - FORMAL SIGN-OFF"))
    w("Approving a threshold makes it the RULE: effective-dated, versioned, with your\n"
      "name on it. The previous version is superseded, not deleted.\n"
      f"{len(waiting)} threshold(s) awaiting approval.\n")

    approved = 0
    for p in waiting:
        ind = p.get("indicator") or {}
        w(f"\n{'-' * W}\n{p['proposal_id']}  {p['indicator_id']}  "
          f"{(ind.get('name') or '')[:44]}\n")
        w(f"  route {p.get('route')}  ·  validation {p.get('validation_status')}  ·  "
          f"recording {p.get('record_frequency') or 'unset'}\n")

        # Values passed on the command line seed the record, so --residual-risk and
        # --second-line complete a threshold without anyone having to sit at a prompt.
        # Anything still missing after that is asked for.
        extra = dict(extra_record or {})
        missing = [m for m in record_mod.missing_fields(p) if m[0] not in extra]
        if extra:
            w("\n  Supplied on the command line: %s\n" % ", ".join(sorted(extra)))
        if missing:
            w("\n  The minimum record is incomplete. These are required before approval:\n")
            for field, label, source in missing:
                if field in ("residual_risk_consequence", "second_line_reviewer"):
                    answer = ask(f"    {label}\n      > ")
                    if answer.lower() in ("quit", "q"):
                        w("\nStopped. Nothing further was approved.\n")
                        return 0
                    if answer.lower() in ("s", "skip"):
                        break
                    if answer:
                        extra[field] = answer
                else:
                    w(f"    {label} - cannot be supplied here ({source})\n")

        probe = dict(p, **extra)
        probe["record_gaps"] = record_mod.gaps_text(probe)
        blockers, warnings = check_gates(probe, approver or "unknown")
        if blockers:
            w("\n  CANNOT APPROVE:\n")
            for b in blockers:
                for line in _wrap(b, 74):
                    w(f"    {line}\n")
            w("  Skipped.\n")
            continue

        for warning in warnings:
            for line in _wrap("WARNING: " + warning, 74):
                w(f"  {line}\n")

        choice = ask("\n  Approve this threshold? [y/N/q] ", default="n").lower()
        if choice in ("q", "quit"):
            break
        if not choice.startswith("y"):
            w("  Not approved.\n")
            continue

        note = ask("  Note for the record (optional) > ")
        self_reason = None
        if (p.get("chosen_by") or "").strip().lower() == (approver or "").strip().lower():
            self_reason = ask("  You also chose this threshold. Why are you approving "
                              "your own? > ")
            if not self_reason:
                w("  A self-approval needs a written reason. Not approved.\n")
                continue
        try:
            approval_id, warns = approve(conn, p, approver, note=note,
                                         self_approval_reason=self_reason,
                                         extra_record=extra)
        except ValueError as exc:
            w(f"  {exc}\n  Not approved.\n")
            continue
        approved += 1
        w(f"  APPROVED as {approval_id}, effective {dt.date.today()}. "
          f"Version {store.next_version(conn, p['indicator_id']) - 1}.\n")

    w(f"\n{approved} threshold(s) approved. See them with:  python main.py signoff --list\n")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Stage 5 - formal sign-off of thresholds.")
    ap.add_argument("--approver", default=None, help="your name (recorded on the approval)")
    ap.add_argument("--indicator", help="only this indicator")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--list", action="store_true", help="what is in force, then exit")
    ap.add_argument("--explain", action="store_true", help="the gates, then exit")
    ap.add_argument("--withdraw", metavar="APPROVAL_ID",
                    help="take an approved threshold out of force")
    ap.add_argument("--reason", default=None, help="reason, for --withdraw")
    # The two minimum-record fields the library cannot supply. Exposed as flags so a
    # threshold can be completed and approved in one non-interactive command - the
    # alternative was editing the database by hand, which is exactly the sort of
    # unrecorded change sign-off exists to prevent.
    ap.add_argument("--residual-risk", dest="residual_risk", default=None,
                    metavar="TEXT",
                    help="residual-risk consequence: what a breach means for the residual "
                         "risk rating")
    ap.add_argument("--second-line", dest="second_line", default=None, metavar="NAME",
                    help="second-line reviewer who provided independent challenge")
    ap.add_argument("--supply-only", action="store_true",
                    help="write the supplied fields onto the proposal and stop, without "
                         "approving anything")
    ap.add_argument("--gaps", action="store_true",
                    help="list every threshold's outstanding minimum-record fields, "
                         "then exit")
    args = ap.parse_args()
    w = sys.stdout.write

    if args.explain:
        return cmd_explain(w)

    conn = dbmod.connect()
    try:
        try:
            store.require_tables(conn)
        except store.Stage5NotInstalled as exc:
            w(f"\n{exc}\n")
            return 2

        if args.list:
            return cmd_list(w, conn)

        if args.gaps:
            return cmd_gaps(w, conn, indicator_id=args.indicator)

        extra = {}
        if args.residual_risk:
            extra["residual_risk_consequence"] = args.residual_risk
        if args.second_line:
            extra["second_line_reviewer"] = args.second_line

        if args.supply_only:
            if not extra:
                w("Nothing supplied. Pass --residual-risk and/or --second-line.\n")
                return 2
            if not args.indicator:
                w("--supply-only writes onto one threshold, so name it:\n"
                  "    python main.py signoff --supply-only --indicator IAM-KRI-007 \\\n"
                  "        --residual-risk \"...\" --second-line \"...\"\n")
                return 2
            return cmd_supply(w, conn, args.indicator, extra)

        if args.withdraw:
            reason = args.reason or ask("Reason for withdrawing it > ")
            if not reason:
                w("A withdrawal needs a reason. Nothing changed.\n")
                return 2
            who = args.approver or ask("Your name > ")
            n = store.withdraw(conn, args.withdraw, who, reason)
            w(f"{'Withdrawn' if n else 'No approved threshold with that id'}: "
              f"{args.withdraw}\n")
            return 0 if n else 2

        who = args.approver
        if not who:
            try:
                who = input("Your name (recorded on every approval) > ").strip()
            except (EOFError, KeyboardInterrupt):
                w("\n\nSign-off records an approver, and stdin is not a terminal.\n"
                  "Pass it explicitly:  python main.py signoff --approver \"A. Khan\"\n"
                  "Or review what is waiting:  python main.py signoff --list\n")
                return 2
        if not who:
            w("An approver must be named. Nothing was approved.\n")
            return 2
        return run(conn, approver=who, indicator_id=args.indicator, limit=args.limit,
                   extra_record=extra or None)
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
