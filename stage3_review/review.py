"""Stage 3 - the human check. An interactive review session.

  You type a risk -> the agent shortlists -> you rule on each candidate ->
  the ruling is recorded -> accepted indicators carry forward to threshold design.

Stage 3 tasks covered:
  3.1  present candidates with full detail        -> the `d <n>` command
  3.2  accept / reject / request-more-evidence    -> the three decisions, with notes
  3.3  persist confirmed indicators forward       -> store.accepted_for_thresholds
  3.4  log every decision incl. rejections        -> everything lands in review_decision

What this does NOT do, deliberately: set a threshold, activate anything, or change the
indicator library. Accepting an indicator here means "yes, measure this risk with this" -
nothing more. Thresholds are Stage 4; formal sign-off is Stage 5.

Run:
  python main.py review
  python main.py review --reviewer "A. Khan" --top 5
  python main.py review --show-forward          # what is queued for threshold design
  python main.py review --log                   # the decision history
"""
import argparse
import datetime as dt
import os
import re
import sys

from core import db as dbmod
from stage3_review import store
from core.config import ranking_settings
from core.llm import make_llm
from stage2_search.search import recommend_indicators

WIDTH = 84
RULE = "-" * WIDTH
YES_NO = {"y": True, "yes": True, "n": False, "no": False}

HELP = """
At the decision prompt:
  1 3 5        accept these numbered candidates (space or comma separated)
  w1 w2        accept a HELD-BACK candidate (promoting it overrides the quality bar,
               so a written reason is required for each one)
  all          accept every RECOMMENDED candidate. Does NOT include the held-back ones -
               those were excluded by the quality bar and need an explicit override
  all w1       every recommended candidate PLUS that one held-back candidate
  none         accept nothing from this shortlist
  d 2          show FULL DETAIL for candidate 2 (or 'd w1')
  ?            this help
  skip         abandon this risk without recording anything
  quit         leave the session
Anything you do not accept, you will be asked to mark rejected or deferred.
"""


# ------------------------------------------------------------------ input helpers
def _drain_stdin():
    """Throw away anything typed while the agent was busy.

    The search takes ~20 seconds. Anything tapped during that wait - including a stray
    Enter - sits in the terminal buffer and is swallowed by the NEXT prompt, which then
    appears to answer itself. That is how the ACCEPT prompt could flash past without
    stopping.

    Only drains a real terminal: when stdin is a pipe (tests, scripted runs) the buffered
    content IS the intended input and must not be discarded.
    """
    if not sys.stdin.isatty():
        return
    try:
        import msvcrt                      # Windows
        while msvcrt.kbhit():
            msvcrt.getwch()
    except ImportError:
        try:
            import termios                 # POSIX
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
        except Exception:                  # noqa: BLE001 - draining is best-effort
            pass


def ask(prompt, default=None, drain=False):
    """input() that survives a piped/closed stdin instead of crashing on EOF.

    `drain=True` on any prompt that follows a long wait, so a keystroke typed during it
    cannot auto-answer the question.
    """
    if drain:
        _drain_stdin()
    try:
        raw = input(prompt).strip()
    except EOFError:
        return "quit" if default is None else default
    return raw or (default or "")


def ask_yes_no(prompt, default=True):
    raw = ask(f"{prompt} [{'Y/n' if default else 'y/N'}] ").lower()
    return YES_NO.get(raw, default)


# ------------------------------------------------------------------ display
def banner(text, char="="):
    return f"\n{char * WIDTH}\n{text}\n{char * WIDTH}\n"


def show_shortlist(w, res):
    """The shortlist, numbered so the reviewer can refer to rows."""
    rec, weak = res["candidates"], res["weak_candidates"]

    if res["no_good_match"]:
        w(banner("NO GOOD MATCH IN THE LIBRARY"))
        w(f"{res['no_good_match_reason']}\n")
        if res.get("note"):
            w(f"\nAgent note: {res['note']}\n")
        w("\nNothing can be accepted for this risk. The correct outcome is to PROPOSE a\n"
          "NEW indicator for review - which is a separate exercise, not something the\n"
          "agent may do on its own.\n")
        return

    w(banner(f"AI SHORTLIST - {len(rec)} recommended, {len(weak)} held back"))
    if res.get("note"):
        w(f"Agent note: {res['note']}\n\n")

    w(f"{'#':>3}  {'SCORE':>5}  {'EW':>3}  {'TYPE':<4}  {'ID':<14}  NAME\n{RULE}\n")
    for i, c in enumerate(rec, 1):
        _cand_line(w, str(i), c)
    if weak:
        w(f"\nHELD BACK BY THE QUALITY BAR - not recommended, accept only with reason\n{RULE}\n")
        for i, c in enumerate(weak, 1):
            _cand_line(w, f"w{i}", c)

    if res.get("overlaps"):
        w(f"\n!! DUPLICATE / OVERLAP WARNINGS ({len(res['overlaps'])})\n{RULE}\n")
        for o in res["overlaps"]:
            w(f"   [{o.get('verdict','SUSPECTED')}] {o['indicator_a']} <-> {o['indicator_b']}\n")
            if o.get("reason"):
                w(f"      {o['reason']}\n")
            w(f"      {o['note']}\n")
        w("   -> Accepting both means collecting the same measurement twice.\n")

    if any(c.get("id_prefix_conflict") for c in rec + weak):
        w("\n ! = this indicator's ID contradicts its own type. The TYPE column shown is\n"
          "     authoritative; the ID is only a serial number. Data issue, not a ranking error.\n")


def _cand_line(w, label, c):
    ew = "yes" if c.get("early_warning") else "-"
    flag = "!" if c.get("id_prefix_conflict") else " "
    link = " *already linked" if c.get("already_linked") else ""
    w(f"{label:>3}{flag} {str(c.get('score')):>5}  {ew:>3}  {c['type']:<4}  "
      f"{c['indicator_id']:<14}  {c['name']}{link}\n")
    w(f"      why: {c.get('rationale')}\n")
    if c.get("band_reason"):
        w(f"      HELD BACK: {c['band_reason']}\n")


def show_detail(w, conn, candidate):
    """Task 3.1 - the full packet for one indicator, with confirmation status shown."""
    full = dbmod.get_indicator_full(conn, candidate["indicator_id"])
    if not full:
        w("   (no detail found)\n")
        return

    def flagged(value, confirmed):
        mark = "CONFIRMED" if confirmed else "** UNCONFIRMED - AI-suggested placeholder **"
        return f"{value or '-'}   [{mark}]"

    w(banner(f"{full['indicator_id']}  [{full['indicator_type']}]  {full['name']}", "-"))
    w(f"AI score / rationale : {candidate.get('score')} - {candidate.get('rationale')}\n")
    w(f"Early warning        : {'yes' if candidate.get('early_warning') else 'no'}\n")
    w(f"Departments          : {'; '.join(full['departments']) or '-'}\n")
    w(f"Risk theme           : {full.get('risk_theme_raw') or '-'}\n\n")

    w(f"What it measures     : {(full.get('definition') or '-').strip()}\n")
    w(f"Formula              : {(full.get('formula') or '-').strip()}\n")
    w(f"Unit / frequency     : {full.get('unit') or '-'} / {full.get('frequency') or '-'}\n")
    if full.get("example_risk_scenario"):
        w(f"Example scenario     : {full['example_risk_scenario'].strip()}\n")
    w("\n")

    w("--- Can we actually measure this? (all placeholders need owner sign-off) ---\n")
    w(f"Data source          : {flagged(full.get('data_source'), full.get('data_source_confirmed'))}\n")
    w(f"Data owner           : {flagged(full.get('data_owner'), full.get('data_owner_confirmed'))}\n")
    w(f"Threshold basis      : {flagged(full.get('threshold_basis'), full.get('threshold_basis_confirmed'))}\n\n")

    w("--- Threshold TEXT as it stands (Stage 4 designs the real rule, not you, not now) ---\n")
    w(f"{(full.get('threshold_raw') or '-').strip()}\n")
    rules = full.get("threshold_rules") or []
    if rules:
        low = [r for r in rules if r.get("parse_confidence") == "low"]
        w(f"Parsed into {len(rules)} machine-readable condition(s)"
          + (f", {len(low)} of them LOW confidence - needs a human eye" if low else "") + "\n")
    w("\n")

    w(f"Evidence required    : {(full.get('evidence_requirement') or '-').strip()}\n")
    w(f"On breach            : {(full.get('trigger_action') or '-').strip()}\n")
    w(f"Escalation route     : {(full.get('escalation_route') or '-').strip()}\n")
    w(f"Reported to          : {full.get('report_to') or '-'}\n")
    w(f"Status / validation  : {full.get('status') or '-'} / {full.get('validation_required') or '-'}\n")

    linked = full.get("linked_risks") or []
    if linked:
        w(f"\nAlready used by {len(linked)} risk(s): "
          f"{', '.join(r['risk_id'] for r in linked[:12])}"
          f"{' ...' if len(linked) > 12 else ''}\n")
    w(f"Source reference     : {full.get('source_reference') or '-'}\n")
    w(RULE + "\n")


# ------------------------------------------------------------------ selection
def parse_selection(raw, n_rec, n_weak):
    """Turn '1 3 w2' into (['1','3','w2'], errors). Accepts commas or spaces."""
    picks, errors = [], []
    for token in raw.replace(",", " ").split():
        token = token.lower()
        if token.startswith("w"):
            body = token[1:]
            if body.isdigit() and 1 <= int(body) <= n_weak:
                picks.append(token)
            else:
                errors.append(token)
        elif token.isdigit() and 1 <= int(token) <= n_rec:
            picks.append(token)
        else:
            errors.append(token)
    return list(dict.fromkeys(picks)), errors


def label_map(res):
    """label -> (candidate, band, rank). '1'.. for recommended, 'w1'.. for weak."""
    out = {}
    for i, c in enumerate(res["candidates"], 1):
        out[str(i)] = (c, "recommended", i)
    for i, c in enumerate(res["weak_candidates"], 1):
        out[f"w{i}"] = (c, "weak", i)
    return out


def decision_row(candidate, band, rank, decision, note, now):
    return {
        "indicator_id": candidate["indicator_id"],
        "decision": decision,
        "reviewer_note": note or None,
        "decided_at": now,
        "band": band,
        "rank_shown": rank,
        "ai_score": candidate.get("score"),
        "ai_rationale": candidate.get("rationale"),
        "early_warning": 1 if candidate.get("early_warning") else 0,
        "already_linked": 1 if candidate.get("already_linked") else 0,
        "id_type_conflict": 1 if candidate.get("id_prefix_conflict") else 0,
    }


# ------------------------------------------------------------------ one risk
def review_one_risk(w, conn, llm, risk_text, reviewer, top_k, settings):
    """Returns 'continue' or 'quit'."""
    w("\n...asking the AI (this takes a few seconds)\n")
    res = recommend_indicators(risk_text, top_k=top_k, llm=llm, conn=conn)
    show_shortlist(w, res)

    now = dt.datetime.now()
    session = {
        # session_id is deliberately NOT pre-assigned: save_review() allocates it inside
        # the transaction so it can retry on a collision with a concurrent writer
        "created_at": now,
        "reviewer": reviewer,
        "risk_input": risk_text,
        "input_type": res["resolved_as"],
        "risk_id": res["risk_id"],
        "model": llm.model,          # the interface property, not OpenRouterClient internals
        "min_score": settings.min_score,
        "relative_drop": settings.relative_drop,
        "candidates_shown": len(res["candidates"]) + len(res["weak_candidates"]),
        "no_good_match": 1 if res["no_good_match"] else 0,
        "agent_note": res.get("note"),
        "status": "completed",
    }

    # ---- abstention: nothing to rule on, but the event is still worth recording ----
    if res["no_good_match"]:
        if ask_yes_no("\nRecord that the library had no match for this risk?"):
            session_id = store.save_review(conn, session, [], when=now)
            w(f"Recorded {session_id} - no match, no indicator accepted.\n")
        return "continue"

    labels = label_map(res)
    n_rec, n_weak = len(res["candidates"]), len(res["weak_candidates"])

    # ---- accept ----
    accepted = []
    while True:
        # drain: this prompt follows the AI call, so a keystroke typed during that wait
        # would otherwise auto-answer it
        # 'all' is spelled out as "recommended only" because it otherwise reads as
        # "everything on screen", and it deliberately does NOT include the held-back
        # candidates - promoting one of those is an override that needs its own reason.
        raw = ask(f"\nWhich do you ACCEPT? (1..{n_rec}"
                  + (f", w1..w{n_weak}" if n_weak else "")
                  + f", all = the {n_rec} recommended"
                  + (f" (NOT the {n_weak} held back)" if n_weak else "")
                  + ", none, 'd <n>' detail, '?' help) > ", drain=True)
        low = raw.lower()

        # An empty answer is NOT a silent "accept nothing". It used to fall through every
        # branch to parse_selection(""), which returns no picks and no errors, so the
        # prompt appeared to skip itself and the reviewer was marched into rejecting the
        # whole shortlist. Accepting nothing must be stated explicitly with 'none'.
        if not low:
            w("   Nothing entered. Type the numbers you accept (e.g. '1 3'), "
              "'all', 'none', or '?' for help.\n")
            continue

        if low in ("quit", "q"):
            return "quit"
        if low == "skip":
            w("Skipped - nothing recorded.\n")
            return "continue"
        if low in ("?", "help"):
            w(HELP)
            continue
        # only a real detail request: 'd', 'd2', 'd w1'. Not every word starting with d,
        # which previously swallowed things like 'done' into this branch.
        if low == "d" or re.match(r"^d\s*w?\d+$", low):
            target = low[1:].strip()
            if not target:
                w("   Which one? Use 'd 1' (or 'd w1' for a held-back candidate).\n")
            elif target in labels:
                show_detail(w, conn, labels[target][0])
            else:
                w(f"   no candidate '{target}'. Try 'd 1'.\n")
            continue
        if low == "none":
            accepted = []
            w("   Accepting nothing from this shortlist.\n")
            break

        # 'all' means every RECOMMENDED candidate, and may be combined with held-back
        # labels: 'all w1' = the whole recommended band plus that one override. Without
        # this, 'all w1' failed with "didn't understand: all", which is a poor answer to
        # a perfectly reasonable request.
        tokens = low.replace(",", " ").split()
        use_all = "all" in tokens
        rest = " ".join(t for t in tokens if t != "all")

        picks, errors = parse_selection(rest, n_rec, n_weak) if rest else ([], [])
        if errors:
            w(f"   didn't understand: {', '.join(errors)}. Type '?' for help.\n")
            continue
        if not use_all and not picks:
            # e.g. the reviewer typed punctuation only - never treat that as 'none'
            w("   No valid candidate numbers found. Type 'none' if you accept nothing.\n")
            continue

        accepted = [str(i) for i in range(1, n_rec + 1)] if use_all else []
        accepted += [p for p in picks if p not in accepted]

        if use_all:
            promoted = [p for p in accepted if p.startswith("w")]
            w(f"   Accepting the {n_rec} RECOMMENDED candidate(s)"
              + (f" plus {', '.join(promoted)}.\n" if promoted else ".\n"))
            still_held = n_weak - len(promoted)
            if still_held > 0:
                w(f"   The other {still_held} held-back candidate(s) are NOT included - the "
                  f"quality bar excluded them, so promoting one is an override that needs "
                  f"its own reason.\n"
                  f"   You will be asked to reject or defer each of them next. To accept "
                  f"one instead, answer 'all w1' (or '1 2 w1').\n")
        break

    # ---- notes on acceptances; weak promotions must be justified ----
    decisions = []
    for lab in accepted:
        cand, band, rank = labels[lab]
        if band == "weak":
            w(f"\n{cand['indicator_id']} was HELD BACK: {cand.get('band_reason')}\n")
            note = ask("  Reason for accepting it anyway (required) > ")
            while not note:
                note = ask("  A reason is required to override the quality bar > ")
        else:
            note = ask(f"  Note for {cand['indicator_id']} (optional) > ", default="")
        decisions.append(decision_row(cand, band, rank, "accepted", note, now))

    # ---- everything else: rejected or deferred ----
    #
    # Enter used to default to 'reject'. That was wrong: this prompt comes straight after
    # a run of OPTIONAL "Note for ..." prompts where Enter is harmless, so the habit of
    # pressing Enter carries over and silently rejects the whole held-back band. A
    # rejection is a recorded decision that feeds the feedback store - it must be typed,
    # not inherited from momentum. 'a' is offered so accepting here is still possible
    # without restarting the risk.
    remaining = [lab for lab in labels if lab not in accepted]
    if remaining:
        w(f"\n{len(remaining)} candidate(s) not accepted yet. Decide each one:\n"
          "  r = reject   |   e = request more evidence (defer)   |   "
          "a = accept after all\n"
          "  (no default - type one letter. 'q' abandons this risk without recording.)\n")
        for lab in remaining:
            cand, band, rank = labels[lab]
            prompt = (f"  {lab:>3} {cand['indicator_id']:<14} {cand['name'][:40]} "
                      f"[r/e/a] > ")
            while True:
                choice = ask(prompt).lower()
                if choice in ("q", "quit"):
                    w("   Abandoned - nothing recorded for this risk.\n")
                    return "continue"
                if choice and choice[0] in ("r", "e", "a"):
                    choice = choice[0]
                    break
                w("       Type 'r' to reject, 'e' to defer, or 'a' to accept it.\n")

            if choice == "a":
                # promoting a held-back candidate is still an override needing a reason
                if band == "weak":
                    w(f"       {cand['indicator_id']} was HELD BACK: "
                      f"{cand.get('band_reason')}\n")
                    note = ask("       Reason for accepting it anyway (required) > ")
                    while not note:
                        note = ask("       A reason is required to override the "
                                   "quality bar > ")
                else:
                    note = ask("       Note (optional) > ", default="")
                decisions.append(decision_row(cand, band, rank, "accepted", note, now))
                continue

            decision = "deferred" if choice == "e" else "rejected"
            note = ask("       reason (optional, helps improve the AI) > ", default="")
            decisions.append(decision_row(cand, band, rank, decision, note, now))

    # ---- confirm then save ----
    counts = {}
    for d in decisions:
        counts[d["decision"]] = counts.get(d["decision"], 0) + 1
    w(banner("ABOUT TO RECORD", "-"))
    w(f"Reviewer : {reviewer}   (a session id is allocated when you save)\n")
    w(f"Risk     : {risk_text[:70]}\n")
    w(f"Decisions: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + "\n")
    for d in decisions:
        if d["decision"] == "accepted":
            w(f"   ACCEPTED  {d['indicator_id']}  (score {d['ai_score']})\n")

    if not ask_yes_no("\nSave this?"):
        w("Not saved.\n")
        return "continue"

    # This connection was opened before a ~20 second model call and however long the
    # reviewer took over six decisions, so the server may have closed it as idle. Checked
    # HERE, at the one point where a dropped connection would lose work somebody has already
    # done, rather than letting the insert be where they find out.
    conn = dbmod.ensure_alive(conn)

    # one transaction for the session AND its decisions: two commits could leave a session
    # row with no judgement recorded against it
    session_id = store.save_review(conn, session, decisions, when=now)
    w(f"\nSaved {session_id}: {len(decisions)} decision(s) recorded.\n")
    if counts.get("accepted"):
        w(f"{counts['accepted']} indicator(s) now queued for THRESHOLD DESIGN (Stage 4).\n"
          f"No threshold has been set and nothing is active.\n")
    return "continue"


# ------------------------------------------------------------------ reports
def show_forward(w, conn, risk_id=None):
    rows = store.accepted_for_thresholds(conn, risk_id=risk_id)
    w(banner("ACCEPTED - QUEUED FOR THRESHOLD DESIGN (Stage 4)"))
    if not rows:
        w("Nothing accepted yet.\n")
        return
    for r in rows:
        w(f"{r['indicator_id']:<14} [{r['indicator_type']}] {r['name']}\n")
        w(f"   risk    : {r['risk_id'] or '(free text)'} - {(r['risk_input'] or '')[:58]}\n")
        w(f"   accepted: {r['session_id']} by {r['reviewer']} on {r['decided_at']:%Y-%m-%d %H:%M}"
          f"  (AI score {r['ai_score']})\n")
        if r.get("reviewer_note"):
            w(f"   note    : {r['reviewer_note']}\n")
        w(f"   basis   : {r['threshold_basis'] or '-'}  |  threshold text starts as: "
          f"{(r['threshold_raw'] or '-').strip()[:52]}\n\n")
    w(f"{len(rows)} indicator(s) queued.\n")


def show_log(w, conn):
    rows = store.decision_log(conn)
    w(banner("DECISION LOG - every ruling, including rejections (task 3.4)"))
    if not rows:
        w("No decisions recorded yet.\n")
        return
    w(f"{'WHEN':<17} {'SESSION':<16} {'DECISION':<9} {'BAND':<12} {'SCORE':>5}  INDICATOR\n{RULE}\n")
    for r in rows:
        w(f"{r['decided_at']:%Y-%m-%d %H:%M}  {r['session_id']:<16} {r['decision']:<9} "
          f"{r['band']:<12} {str(r['ai_score']):>5}  {r['indicator_id']} {r['name'][:28]}\n")
    path = store.export_decisions_csv(conn)
    w(f"\n{len(rows)} decision(s). Exported: {path}\n")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="Stage 3 - human review of AI indicator shortlists.")
    ap.add_argument("--reviewer", default=None, help="your name (recorded against decisions)")
    ap.add_argument("--top", type=int, default=8, help="max candidates per risk (default 8)")
    ap.add_argument("--show-forward", action="store_true",
                    help="list indicators accepted so far, then exit")
    ap.add_argument("--log", action="store_true", help="show the decision log, then exit")
    ap.add_argument("--risk", default=None,
                    help="review a single risk non-interactively-ish, then exit")
    args = ap.parse_args()

    w = sys.stdout.write
    conn = dbmod.connect()
    try:
        try:
            store.require_tables(conn)
        except store.Stage3NotInstalled as exc:
            w(f"\n{exc}\n")
            return 2

        if args.show_forward:
            show_forward(w, conn)
            return 0
        if args.log:
            show_log(w, conn)
            return 0

        reviewer = args.reviewer or ask("Your name (recorded against every decision) > ")
        if not reviewer or reviewer.lower() in ("quit", "q"):
            w("No reviewer name - nothing to record. Exiting.\n")
            return 1

        settings = ranking_settings()
        llm = make_llm()

        w(banner("STAGE 3 - HUMAN REVIEW SESSION"))
        w(f"Reviewer   : {reviewer}\n")
        w(f"Quality bar: score >= {settings.min_score:g} AND within "
          f"{settings.relative_drop:g} points of the top candidate\n")
        w("The AI recommends. You decide. Nothing is activated and no threshold is set\n"
          "here - accepted indicators are queued for Stage 4.\n")
        w("\nType a risk in plain English, or a Risk ID like SEC-IAM-33.\n"
          "'forward' = what you've accepted so far, 'log' = history, 'quit' = leave.\n")

        risks = [args.risk] if args.risk else []
        while True:
            if risks:
                risk_text = risks.pop(0)
                w(f"\nRISK > {risk_text}\n")
            else:
                if args.risk:
                    break
                # drain: this prompt follows the previous risk's AI call and save
                risk_text = ask("\nRISK > ", drain=True)

            low = risk_text.lower()
            if low in ("quit", "q", "exit"):
                break
            if not risk_text:
                continue
            if low == "forward":
                show_forward(w, conn)
                continue
            if low == "log":
                show_log(w, conn)
                continue

            if review_one_risk(w, conn, llm, risk_text, reviewer, args.top, settings) == "quit":
                break

        w("\nSession ended. Recorded decisions are in review_session / review_decision.\n")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
