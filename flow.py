"""The guided session. One command, the whole job, in plain language.

`python main.py` lands here. It replaced a flat 12-item menu of stage numbers, which told
you what the tool COULD do but never what to do NEXT - so you had to already understand
the pipeline to use it.

Three things this does that a menu cannot:

  WHERE YOU ARE   a plain-English state summary read live from the database, so the
                  session opens by telling you what has been done and what is waiting.
  WHAT NEXT       one suggested next step, chosen from that state. Press Enter to take it.
  CHAINING        the steps run into each other. Finish reviewing a risk and it offers to
                  set thresholds for exactly the indicators you just accepted, then offers
                  to record their first values. No remembering a second command.

You can still jump straight to any step, and `python main.py <command>` keeps working for
scripting. Nothing here changes what the stages DO - it only changes how they are reached.
"""
import sys

from core import db as dbmod
from core.config import llm_settings, ranking_settings
from core.llm import make_llm

W = 78


def w(text):
    sys.stdout.write(text)


def rule(char="-"):
    w(char * W + "\n")


def ask(prompt, default=None):
    try:
        raw = input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        return "quit" if default is None else default
    return raw or (default or "")


# ------------------------------------------------------------------ state
def read_state(conn):
    """Everything the dashboard and the next-step logic need, in one pass."""
    from stage3_review import store as review_store
    from stage4_thresholds import store as threshold_store
    from stage6_tracking import store as tracking_store

    state = {"ready": False, "error": None}
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) n FROM indicator")
        state["indicators"] = cur.fetchone()["n"]

        if not review_store.tables_ready(conn) or not threshold_store.tables_ready(conn):
            state["error"] = "tables_missing"
            return state

        decisions = review_store.decision_log(conn)
        accepted = review_store.accepted_for_thresholds(conn)
        chosen = threshold_store.get_chosen(conn)
        chosen_ids = {p["indicator_id"] for p in chosen}

        # accepted_for_thresholds() returns one row per (session, indicator), so an
        # indicator accepted in two sessions appears twice. Dedupe by indicator, or the
        # dashboard reads "2 still need a threshold: IAM-KRI-002, IAM-KRI-002".
        pending, seen = [], set()
        for a in accepted:
            iid = a["indicator_id"]
            if iid in chosen_ids or iid in seen:
                continue
            seen.add(iid)
            pending.append(a)

        state.update({
            "ready": True,
            "sessions": len({d["session_id"] for d in decisions}),
            "decisions": len(decisions),
            "accepted": len({a["indicator_id"] for a in accepted}),
            "chosen": len(chosen),
            "pending_threshold": pending,
            "observations": tracking_store.observation_count(conn),
            "chosen_rows": chosen,
            "due_now": [p for p in chosen if _is_due(p)],
            "never_recorded": [p for p in chosen
                               if tracking_store.observation_count(
                                   conn, p["indicator_id"]) == 0],
        })
    except Exception as exc:                                  # noqa: BLE001
        state["error"] = f"{type(exc).__name__}: {exc}"
    return state


def _is_due(proposal):
    import datetime as dt
    due = proposal.get("next_due")
    return due is None or due <= dt.date.today()


# ------------------------------------------------------------------ dashboard
def dashboard(state):
    w("\n" + "=" * W + "\n")
    w("  AI INDICATOR AGENT\n")
    w("  The AI recommends. You decide. Nothing goes live on its own.\n")
    w("=" * W + "\n")

    if state.get("error") == "tables_missing":
        w("\n  FIRST RUN - the working tables do not exist yet.\n")
        w("  Choose 's' below to create them (safe, takes a second).\n")
        return
    if state.get("error"):
        w(f"\n  Cannot read the database: {state['error']}\n")
        w("  Choose 'c' to run a full check.\n")
        return

    w("\n  WHERE YOU ARE\n")
    w(f"    Indicator library      {state['indicators']} indicators, ready\n")
    w(f"    Risks you've reviewed  {state['sessions']} session(s), "
      f"{state['decisions']} decision(s)\n")
    w(f"    Indicators accepted    {state['accepted']}\n")
    w(f"    Thresholds set         {state['chosen']}"
      + (f"   <-- {len(state['pending_threshold'])} still need one"
         if state["pending_threshold"] else "") + "\n")
    w(f"    Values recorded        {state['observations']}"
      + (f"   <-- {len(state['due_now'])} due now" if state["due_now"] else "") + "\n")


def next_step(state):
    """One suggested action. Returns (key, sentence) or (None, sentence)."""
    if state.get("error") == "tables_missing":
        return "s", "Set up the working tables - nothing can be recorded until they exist."
    if state.get("error"):
        return "c", "Run a full check to find out what is wrong."
    if state["pending_threshold"]:
        n = len(state["pending_threshold"])
        ids = ", ".join(p["indicator_id"] for p in state["pending_threshold"][:3])
        more = f" (+{n - 3} more)" if n > 3 else ""
        return "2", (f"{n} accepted indicator(s) still need a threshold: {ids}{more}")
    if state["never_recorded"]:
        n = len(state["never_recorded"])
        return "3", (f"{n} threshold(s) have never had a value recorded - record the first "
                     f"one to start tracking.")
    if state["due_now"]:
        return "3", f"{len(state['due_now'])} value(s) are due to be recorded."
    if not state["decisions"]:
        return "1", "Start by describing a risk in plain English."
    return "1", "Everything is up to date. Start another risk when you're ready."


# ------------------------------------------------------------------ steps
def step_new_risk(conn, who, llm):
    """Describe a risk -> pick indicators -> then chain into thresholds."""
    from stage3_review import review
    from core.config import ranking_settings

    w("\n" + "=" * W + "\n")
    w("  STEP 1 of 3   DESCRIBE A RISK, PICK INDICATORS\n")
    w("=" * W + "\n")
    w("  Type the risk in plain English, or a Risk ID like SEC-IAM-33.\n")
    w("  The AI will shortlist indicators from the library; you decide on each one.\n")
    w("  ('back' to return to the menu)\n")

    risk = ask("\n  RISK > ")
    if risk.lower() in ("back", "b", "", "quit", "q"):
        return
    settings = ranking_settings()
    w("\n  Working - the AI is ranking 80 indicators against your risk (~20 seconds)...\n")
    outcome = review.review_one_risk(w, conn, llm, risk, who, 8, settings)
    if outcome == "quit":
        return

    # ---- chain: whatever was just accepted now needs a threshold ----
    state = read_state(conn)
    if state.get("ready") and state["pending_threshold"]:
        n = len(state["pending_threshold"])
        w("\n" + "-" * W + "\n")
        w(f"  NEXT: {n} indicator(s) you accepted need a threshold.\n")
        if ask("  Set them now? [Y/n] > ", default="y").lower().startswith("y"):
            step_thresholds(conn, who, llm)


def step_thresholds(conn, who, llm):
    """Every accepted indicator without a threshold, one at a time."""
    from stage4_thresholds import choose

    w("\n" + "=" * W + "\n")
    w("  STEP 2 of 3   SET A THRESHOLD FOR EACH INDICATOR\n")
    w("=" * W + "\n")
    w("  For each indicator you'll see every threshold option its data supports, with the\n")
    w("  actual numbers. The AI names a method; a calculator works out every figure.\n")
    w("  You choose one, then say how often the value will be recorded.\n")
    w("  ('s' to skip an indicator, 'q' to stop and come back later)\n")

    choose.run(conn, who, llm=llm)

    state = read_state(conn)
    if state.get("ready") and state["never_recorded"]:
        w("\n" + "-" * W + "\n")
        w(f"  NEXT: {len(state['never_recorded'])} threshold(s) have no value recorded yet.\n")
        if ask("  Record the first values now? [Y/n] > ", default="y").lower().startswith("y"):
            step_record(conn, who)


def step_record(conn, who):
    from stage6_tracking import cli as tracking_cli

    w("\n" + "=" * W + "\n")
    w("  STEP 3 of 3   RECORD THIS PERIOD'S VALUES\n")
    w("=" * W + "\n")
    w("  You type the measured value. Nothing is fetched or estimated - the agent has no\n")
    w("  access to source systems. It tells you the band as soon as you enter a number.\n")
    w("  (Enter to skip an indicator, 'q' to stop)\n")

    tracking_cli.cmd_record(w, conn, None, who, None)

    w("\n" + "-" * W + "\n")
    if ask("  Show the tracking table? [Y/n] > ", default="y").lower().startswith("y"):
        tracking_cli.cmd_track(w, conn)


def step_track(conn):
    from stage6_tracking import cli as tracking_cli
    tracking_cli.cmd_track(w, conn)


def step_lookup(conn, llm):
    """Read-only things people want mid-session. Nothing here records anything."""
    from stage2_search import cli as search_cli
    from stage3_review import review
    from stage4_thresholds import cli as threshold_cli
    from stage6_tracking import cli as tracking_cli

    while True:
        w("\n" + "-" * W + "\n")
        w("  LOOK SOMETHING UP  (nothing here changes or records anything)\n")
        rule()
        w("   1  Try a risk WITHOUT recording anything (just see the shortlist)\n")
        w("   2  What have I accepted so far?\n")
        w("   3  Every decision I've made, including rejections\n")
        w("   4  Thresholds set so far\n")
        w("   5  One indicator's recorded history\n")
        w("   6  Indicators whose ID contradicts their type (data quality)\n")
        w("   7  How does the threshold engine decide? (explanation)\n")
        w("   8  Prove the calculator is deterministic (show the arithmetic)\n")
        w("   b  Back\n")
        choice = ask("\n  > ").lower()

        if choice in ("b", "back", "", "q", "quit"):
            return
        if choice == "1":
            risk = ask("  RISK (not recorded) > ")
            if risk and risk.lower() not in ("b", "back"):
                _run_argv(search_cli.main, [risk, "--show-weak"])
        elif choice == "2":
            review.show_forward(w, conn)
        elif choice == "3":
            review.show_log(w, conn)
        elif choice == "4":
            _run_argv(threshold_cli.main, ["--list"])
        elif choice == "5":
            iid = ask("  Indicator ID (e.g. SOC-KRI-006) > ").upper()
            if iid:
                tracking_cli.cmd_history(w, conn, iid)
        elif choice == "6":
            from stage2_search import dq
            _run_argv(dq.main, [])
        elif choice == "7":
            _run_argv(threshold_cli.main, ["--explain"])
        elif choice == "8":
            series = ask('  Numbers, comma separated [Enter = a sample] > ',
                         default="12,15,9,22,11,14,18,10,13,16,12,19")
            _run_argv(threshold_cli.main, ["--demo-calc", series])
        else:
            w("    Pick a number from the list.\n")


def _run_argv(fn, argv):
    """Call a stage's main() with a synthetic argv, so its own flags keep working."""
    saved = sys.argv
    sys.argv = ["flow"] + list(argv)
    try:
        fn()
    except SystemExit:
        pass
    finally:
        sys.argv = saved


def step_setup():
    import main as main_mod
    return main_mod.cmd_setup([])


def step_check():
    import main as main_mod
    return main_mod.cmd_doctor([])


# ------------------------------------------------------------------ loop
MENU_TEXT = """
  WHAT DO YOU WANT TO DO?

   1  Start a new risk          describe it, pick indicators, set thresholds
   2  Set thresholds            for indicators you've already accepted
   3  Record this period's values
   4  Show the tracking table   risk / indicator / threshold / value / status
   5  Look something up         history, past decisions, explanations
   s  Set up / repair tables    safe, additive
   c  Full system check
   0  Quit
"""


def run(reviewer=None):
    conn = dbmod.connect()
    llm = None
    who = reviewer
    try:
        while True:
            # This loop is paced by a human - reading a shortlist, deciding on six
            # indicators, going to a meeting. MySQL closes an idle connection
            # (`wait_timeout`), and without this the failure lands AFTER the reviewer has
            # typed their decisions. One round trip per menu iteration; nothing spans
            # iterations, so reconnecting here cannot discard an open transaction.
            conn = dbmod.ensure_alive(conn)
            state = read_state(conn)
            dashboard(state)

            key, sentence = next_step(state)
            w(f"\n  SUGGESTED NEXT STEP\n    {sentence}\n")
            w(MENU_TEXT)
            prompt = (f"  > [Enter = option {key}] " if key else "  > ")
            choice = ask(prompt, default=key or "").lower()

            if choice in ("0", "q", "quit", "exit"):
                w("\n  Bye. Everything you decided is saved.\n")
                return 0

            # anything that records needs a name against it
            if choice in ("1", "2", "3") and not who:
                who = ask("\n  Your name (recorded against every decision) > ")
                if not who or who.lower() in ("quit", "q"):
                    who = None
                    continue

            if choice in ("1", "2", "3") and llm is None:
                try:
                    llm = make_llm()
                except Exception as exc:                       # noqa: BLE001
                    w(f"\n  Cannot reach the AI: {exc}\n"
                      "  Check OPENROUTER_API_KEY in .env, then try 'c' for a full check.\n")
                    continue

            if choice == "1":
                step_new_risk(conn, who, llm)
            elif choice == "2":
                step_thresholds(conn, who, llm)
            elif choice == "3":
                step_record(conn, who)
            elif choice == "4":
                step_track(conn)
            elif choice == "5":
                step_lookup(conn, llm)
            elif choice == "s":
                conn.close()
                step_setup()
                conn = dbmod.connect()
            elif choice == "c":
                step_check()
            else:
                w("    Type a number from the list, or 0 to quit.\n")
    finally:
        try:
            conn.close()
        except Exception:                                      # noqa: BLE001
            pass
