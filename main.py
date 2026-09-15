"""THE single entry point. Run this and talk to the agent.

    python main.py                          GUIDED SESSION - start here. It shows where
                                            you are, suggests the next step, and chains
                                            the steps together (see flow.py)
    python main.py review                   Stage 2 + 3 - shortlist, then decide. Records.
    python main.py search "<risk>"          Stage 2 only - prints a shortlist. Records nothing.
    python main.py forward                  what has been accepted, queued for Stage 4
    python main.py log                      the decision history
    python main.py thresholds               Stage 4 - see threshold options, choose one,
                                            then set how often the value gets recorded
    python main.py thresholds --explain      how the four derivation routes are chosen
    python main.py thresholds --list         thresholds chosen so far
    python main.py signoff                  Stage 5 - APPROVE a chosen threshold, so it
                                            becomes an effective-dated rule with a
                                            named approver (--list, --explain)
    python main.py breaches                 the breach register - every Red, who must
                                            act, what is outstanding (--scan, --ack)
    python main.py record                   Stage 6 - enter this period's measured value
    python main.py track                    the table: risk / indicator / threshold / values
    python main.py dq                       indicators whose id contradicts their type
    python main.py dedupe                   near-duplicate scan (uses AI)
    python main.py demo                     build the demonstration workbook (uses AI)
    python main.py overview                 build the implementation workbook (free)
    python main.py pdfs                     render Docs/*.md as PDFs (free)
    python main.py business                 the two BUSINESS deliverables: a Word
                                            overview of the use case, and a
                                            single-sheet workbook walking the
                                            input and each stage output (free)
    python main.py test                     run the automated test suite (offline, no AI,
                                            no database - a few hundredths of a second)
    python main.py test -v                  ...naming every test as it runs
    python main.py campaign                 FULL test campaign - every
                                            perspective against the real
                                            deployment (CLI, API, DB, model)
    python main.py campaign --no-ai         ...without the model-backed checks
    python main.py revalidate               re-test every CURRENT threshold against
                                            today's rules (--apply to act on it)
    python main.py doctor                   health check - is everything wired up?
    python main.py init-db                  FIRST RUN: build the whole database from the
                                            source workbook, in one command
    python main.py setup                    create the review/threshold tables only (safe)
    python main.py status                   stage/task status from steps.json

    python main.py panel                    the old flat menu, if you prefer it

Anything after the command is passed straight through, so the underlying flags still work:

    python main.py review --reviewer "A. Khan" --top 5
    python main.py search "expired firewall rules" --show-weak
    python main.py dedupe --threshold 0.22 --no-llm

Why one file: the stages are separate packages (core, stage0_data, stage2_search,
stage3_review, reports) so the code stays organised, but nobody should have to remember
which folder a script lives in. This routes to all of them.
"""
import os
import sys

# core.config loads .env on import, which also populates KRI_DB_PASS for stage0_data
from core.config import llm_settings, ranking_settings

ROOT = os.path.dirname(os.path.abspath(__file__))
STAGE3_SCHEMA = os.path.join(ROOT, "stage3_review", "05_stage3_schema.sql")
STAGE4_SCHEMA = os.path.join(ROOT, "stage4_thresholds", "06_stage4_schema.sql")
STAGE5_SCHEMA = os.path.join(ROOT, "stage5_signoff", "07_stage5_schema.sql")
STAGE0_SCHEMA = os.path.join(ROOT, "stage0_data", "01_schema.sql")

w = sys.stdout.write
LINE = "=" * 72


def _delegate(module_main, name, argv):
    """Call a sub-command's main() as if it had been invoked directly.

    Rewriting sys.argv rather than re-parsing here means each stage keeps ownership of
    its own flags - add a flag to review.py and it works through main.py immediately,
    with no duplicate argparse to keep in step.
    """
    saved = sys.argv
    sys.argv = [f"main.py {name}"] + list(argv)
    try:
        return module_main() or 0
    finally:
        sys.argv = saved


# ------------------------------------------------------------------ commands
def cmd_review(argv):
    from stage3_review import review
    return _delegate(review.main, "review", argv)


def cmd_search(argv):
    from stage2_search import cli
    if not argv:
        w("Give a risk to search for, e.g.\n"
          '  python main.py search "vendors keep having access after their contract ends"\n')
        return 1
    return _delegate(cli.main, "search", argv)


def cmd_forward(argv):
    from stage3_review import review
    return _delegate(review.main, "forward", ["--show-forward"] + list(argv))


def cmd_log(argv):
    from stage3_review import review
    return _delegate(review.main, "log", ["--log"] + list(argv))


def cmd_thresholds(argv):
    from stage4_thresholds import cli as threshold_cli
    return _delegate(threshold_cli.main, "thresholds", argv)


def cmd_record(argv):
    from stage6_tracking import cli as tracking_cli
    return _delegate(tracking_cli.main, "record", ["--record"] + list(argv))


def cmd_track(argv):
    from stage6_tracking import cli as tracking_cli
    return _delegate(tracking_cli.main, "track", argv)


def cmd_dq(argv):
    from stage2_search import dq
    return _delegate(dq.main, "dq", argv)


def cmd_dedupe(argv):
    from stage2_search import dedupe
    return _delegate(dedupe.main, "dedupe", argv)


def cmd_demo(argv):
    from reports import demo_workbook
    w("Building the demonstration workbook - this makes ~8 AI calls "
      "and takes a few minutes.\n")
    return _delegate(demo_workbook.build, "demo", argv)


def cmd_pdfs(argv):
    from reports import pdf_docs
    w("Rendering the documentation as blue-and-white PDFs (no AI calls)...\n")
    return _delegate(pdf_docs.build, "pdfs", argv)


def cmd_overview(argv):
    from reports import implementation_workbook
    return _delegate(implementation_workbook.build, "overview", argv)


def cmd_init_db(argv):
    """Stand the whole database up from nothing, in one command.

    Exists because the setup was four commands in a required order, and getting the order
    wrong produced confusing errors rather than a clear one. Each step reports what it did
    and stops on the first real failure.

    DESTRUCTIVE by nature: it drops and reloads the library. It refuses to run unless
    either the library is absent or --force is passed, and it warns about recorded review
    decisions and threshold proposals before touching anything.
    """
    import glob

    from core import db as dbmod
    from stage0_data import run_sql

    force = "--force" in argv
    source = next((a for a in argv if a.lower().endswith(".xlsx")), None)
    if source is None:
        found = sorted(glob.glob(os.path.join(ROOT, "Data", "*.xlsx")))
        if not found:
            w("No .xlsx found in Data/. Put the working-set workbook there, or pass a "
              "path:\n  python main.py init-db \"path/to/KRI_System_Working_Set.xlsx\"\n")
            return 2
        source = found[0]
    if not os.path.exists(source):
        w(f"Source workbook not found: {source}\n")
        return 2

    w("\n" + LINE + "\n  INITIALISE THE DATABASE\n" + LINE + "\n")
    w(f"  source workbook : {os.path.relpath(source, ROOT)}\n")

    # --- what exists already, and what is at risk -------------------------------
    existing_rows = None
    at_risk = {"decisions": 0, "proposals": 0, "observations": 0}
    try:
        conn = dbmod.connect()
        try:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) AS n FROM indicator")
            existing_rows = cur.fetchone()["n"]
            for table, key in (("review_decision", "decisions"),
                               ("threshold_proposal", "proposals"),
                               ("indicator_observation", "observations")):
                cur.execute("SHOW TABLES LIKE %s", (table,))
                if cur.fetchone():
                    cur.execute(f"SELECT COUNT(*) AS n FROM `{table}`")
                    at_risk[key] = cur.fetchone()["n"]
        finally:
            conn.close()
    except Exception:                                    # noqa: BLE001 - a fresh install
        w("  current state    : no database or no library tables yet (a fresh install)\n")

    if existing_rows:
        w(f"  current library  : {existing_rows} indicators already loaded\n")
        if any(at_risk.values()):
            w("\n" + "!" * 72 + "\n")
            w("  RECORDED WORK EXISTS AND REFERENCES THE LIBRARY:\n")
            w(f"    {at_risk['decisions']} review decision(s)\n")
            w(f"    {at_risk['proposals']} threshold proposal(s)\n")
            w(f"    {at_risk['observations']} recorded observation(s)\n")
            w("  Reloading the library drops and recreates `indicator` with foreign-key\n"
              "  checks off, so those rows will be left pointing at a rebuilt table.\n")
            w("!" * 72 + "\n")
        if not force:
            if input('\n  Type "INIT" to reload the library, anything else to cancel > '
                     ).strip() != "INIT":
                w("  Cancelled. Nothing was changed.\n"
                  "  To create only the working tables without touching the library:\n"
                  "    python main.py setup\n")
                return 1

    # --- 1. schema --------------------------------------------------------------
    w("\n  [1/4] creating the library schema (10 tables)...\n")
    try:
        run_sql.main(STAGE0_SCHEMA)
    except Exception as exc:                             # noqa: BLE001
        w(f"  FAILED: {type(exc).__name__}: {exc}\n")
        w("  Check MySQL is running and KRI_DB_* in .env are correct "
          "('python main.py doctor').\n")
        return 1

    # --- 2. load ----------------------------------------------------------------
    w("\n  [2/4] loading the workbook (this also parses the thresholds)...\n")
    from stage0_data import load_data
    try:
        load_data.load(source)
    except Exception as exc:                             # noqa: BLE001
        w(f"  FAILED: {type(exc).__name__}: {exc}\n")
        return 1

    # --- 3. working tables ------------------------------------------------------
    w("\n  [3/4] creating the review and threshold tables (additive)...\n")
    if cmd_setup([]) != 0:
        return 1

    # --- 4. verify --------------------------------------------------------------
    w("\n  [4/4] verifying...\n")
    from stage0_data import verify
    verify.main()

    w("\n" + LINE + "\n")
    w("  Database ready. Next:\n")
    w("    python main.py dedupe     build the duplicate verdicts (uses AI, ~1 min)\n")
    w("    python main.py doctor     confirm everything is wired up\n")
    w("    python main.py            start working\n")
    return 0


def cmd_setup(argv):
    """Create the Stage 3 review tables. Safe: additive, IF NOT EXISTS only.

    Rebuilding the Stage 0 library is deliberately NOT the default. 01_schema.sql sets
    FOREIGN_KEY_CHECKS=0 and drops `indicator`, which review_decision has a foreign key
    to - so a rebuild would drop the parent table out from under recorded decisions.
    It needs an explicit flag and a typed confirmation.
    """
    from stage0_data import run_sql

    if "--rebuild-library" in argv:
        w("\n" + "!" * 72 + "\n")
        w("This DROPS AND RECREATES the 10 Stage 0 library tables.\n")
        w("review_decision has a foreign key to `indicator`, and 01_schema.sql disables\n"
          "foreign key checks before dropping it - so any review decisions you have\n"
          "recorded will be left pointing at a table that was dropped and rebuilt.\n")
        try:
            from core import db as dbmod
            from stage3_review import store
            conn = dbmod.connect()
            try:
                n = len(store.decision_log(conn)) if store.tables_ready(conn) else 0
            finally:
                conn.close()
            w(f"\nYou currently have {n} recorded decision(s) at risk.\n")
        except Exception:                                  # noqa: BLE001 - advisory only
            w("\n(could not count existing decisions)\n")
        w("!" * 72 + "\n")
        if input('Type "REBUILD" to proceed, anything else to cancel > ').strip() != "REBUILD":
            w("Cancelled. Nothing was changed.\n")
            return 1
        run_sql.main(STAGE0_SCHEMA)
        w("Library tables rebuilt - they are now EMPTY. Load the data next:\n"
          '  python -m stage0_data.load_data "Data/KRI_System_Working_Set.xlsx"\n'
          "  python -m stage0_data.verify\n")

    w("\nCreating the Stage 3 review tables (additive - cannot lose a decision)...\n")
    run_sql.main(STAGE3_SCHEMA)
    w("Creating the Stage 4 threshold tables (additive - cannot lose a proposal)...\n")
    run_sql.main(STAGE4_SCHEMA)
    w("Creating the Stage 5 approval table and the breach register (additive)...\n")
    run_sql.main(STAGE5_SCHEMA)

    # MySQL has no ADD COLUMN IF NOT EXISTS, so an existing database needs the newer
    # choice/schedule columns added explicitly. Idempotent.
    w("Checking for schema updates...\n")
    from core import db as dbmod
    from stage4_thresholds import migrate
    conn = dbmod.connect()
    try:
        migrate.migrate(conn)
    finally:
        conn.close()

    w("Done. Start reviewing with:  python main.py review\n")
    return 0


def cmd_test(argv):
    """Run the automated suite. No AI, no database, no network - so it always works.

    Wrapped rather than left to `python -m unittest` because the modules under test log at
    INFO and WARNING, and 30 lines of "API_KEYS is not set" between the dots buries the one
    line that matters. Logging is quietened, the result is summarised, and the exit code is
    honest so this can gate a push.
    """
    import logging
    import unittest

    verbose = any(a in ("-v", "--verbose") for a in argv)
    # the suite deliberately exercises the failure paths, which log loudly by design
    logging.disable(logging.WARNING if verbose else logging.CRITICAL)

    w("\n" + LINE + "\n  AUTOMATED TESTS\n" + LINE + "\n")
    suite = unittest.defaultTestLoader.discover(
        start_dir=os.path.join(ROOT, "tests"), top_level_dir=ROOT)
    result = unittest.TextTestRunner(verbosity=2 if verbose else 1,
                                     stream=sys.stdout).run(suite)
    logging.disable(logging.NOTSET)

    w(LINE + "\n")
    passed = result.testsRun - len(result.failures) - len(result.errors)
    w(f"  {passed}/{result.testsRun} passed")
    if result.skipped:
        w(f", {len(result.skipped)} skipped")
    w("\n")
    if result.wasSuccessful():
        w("  These cover the deterministic core: the threshold parser, the statistical\n"
          "  calculator, band validation, which band a value falls into, the quality bar,\n"
          "  duplicate scoring, API authentication. The model and database paths are\n"
          "  covered by 'python main.py doctor' instead.\n")
    else:
        w(f"  {len(result.failures)} failure(s), {len(result.errors)} error(s) above. "
          f"Do not push.\n")
    w(LINE + "\n")
    return 0 if result.wasSuccessful() else 1


def cmd_revalidate(argv):
    """Re-test every current threshold against today's validation rules."""
    from stage4_thresholds import revalidate
    return _delegate(revalidate.main, "revalidate", argv)


def cmd_signoff(argv):
    """Stage 5 - turn a chosen proposal into an approved, effective-dated rule."""
    from stage5_signoff import signoff
    return _delegate(signoff.main, "signoff", argv)


def cmd_breaches(argv):
    """The breach register - every Red, who must act, and what is outstanding."""
    from stage6_tracking import breach
    return _delegate(breach.main, "breaches", argv)


def cmd_business(argv):
    """Build the two business deliverables: the Word overview and the one-sheet workbook.

    Both are generated from the live database via reports/business_story.py - including the
    worked example, which is a real recorded session rather than an illustration. That means
    regenerating them after new activity updates the figures, and the two can never disagree
    with each other because they read the same query set.
    """
    from reports import business_doc, business_workbook
    w("Building the business deliverables from the live database...\n")
    doc = business_doc.build()
    xls = business_workbook.build()
    for path in (doc, xls):
        w(f"  {os.path.relpath(path, ROOT):<44} {os.path.getsize(path) // 1024} KB\n")
    w("\nThe Word document explains the use case; the workbook walks the input and each\n"
      "stage's output using one real example, on a single sheet.\n")
    return 0


def cmd_campaign(argv):
    """Run the full test campaign - every perspective, against the real deployment.

    Separate from `test` because they answer different questions. `test` is 234 offline
    assertions over the deterministic core and takes a moment; this one runs the CLI, starts
    a server, calls the model provider and queries the live database, so it takes minutes and
    can be blocked by things outside the code. Both matter, and neither substitutes.
    """
    from tests import campaign
    saved = sys.argv
    sys.argv = ["campaign"] + list(argv)
    try:
        code = campaign.main()
    finally:
        sys.argv = saved
    if code == 0:
        w("\nGenerate the report documents with:\n"
          "  python -m reports.test_report   &&   python main.py pdfs\n")
    return code


def cmd_doctor(argv):
    """Check everything the agent needs, and say plainly what is missing."""
    ok = True
    w("\n" + LINE + "\n  HEALTH CHECK\n" + LINE + "\n")

    # --- AI provider ---
    #
    # PRESENT IS NOT THE SAME AS WORKING. This used to report "[OK] AI key present" purely
    # because the variable was set, while the provider was rejecting it with 401 "User not
    # found" - so the one command whose job is to say what is wrong reported everything fine
    # and every search failed with a traceback. It now makes one tiny real call.
    s = llm_settings()
    if not s.api_key:
        ok = False
        w("  [FAIL] No OPENROUTER_API_KEY. Put it in .env - searching will not work.\n")
    elif "--offline" in argv:
        w(f"  [INFO] AI key present, model = {s.model} (not verified, --offline)\n")
    else:
        from core.llm import LLMError, make_llm
        try:
            make_llm().chat_json("Reply with strict JSON only.",
                                 'Return exactly {"ok":true}', max_tokens=20)
            w(f"  [OK]   AI provider answered, model = {s.model}\n")
        except LLMError as exc:
            ok = False
            detail = str(exc)
            w(f"  [FAIL] AI key is present but the provider REJECTED it or did not answer.\n"
              f"         {detail[:150]}\n")
            if "401" in detail or "User not found" in detail:
                w("         HTTP 401 means the key itself is wrong, revoked, or the account\n"
                  "         no longer exists. Issue a new key at https://openrouter.ai/keys\n")
            elif "402" in detail:
                w("         HTTP 402 means the account is out of credit.\n")
            elif "429" in detail:
                w("         HTTP 429 is rate limiting - retry shortly.\n")
            w("         Everything that does NOT use the model still works: track, log,\n"
              "         thresholds --list, thresholds --demo-calc, dq, test.\n")
        except Exception as exc:                               # noqa: BLE001
            ok = False
            w(f"  [FAIL] Could not reach the AI provider: {type(exc).__name__}: {exc}\n")

    # --- database ---
    try:
        from core import db as dbmod
        conn = dbmod.connect()
    except Exception as exc:                               # noqa: BLE001
        w(f"  [FAIL] Cannot connect to MySQL: {type(exc).__name__}: {exc}\n")
        w("         Check MySQL is running and KRI_DB_* in .env are right.\n")
        return 1

    try:
        cur = conn.cursor()
        cur.execute("SHOW TABLES")
        tables = {list(r.values())[0] for r in cur.fetchall()}

        library = ["indicator", "risk", "taxonomy", "risk_indicator_map", "threshold_rule"]
        missing = [t for t in library if t not in tables]
        if missing:
            ok = False
            w(f"  [FAIL] Stage 0 tables missing: {', '.join(missing)}\n")
            w("         Load the library first (see python main.py setup --help).\n")
        else:
            counts = {}
            for t in library:
                cur.execute(f"SELECT COUNT(*) n FROM `{t}`")
                counts[t] = cur.fetchone()["n"]
            w(f"  [OK]   Stage 0 library: {counts['indicator']} indicators, "
              f"{counts['risk']} risks, {counts['risk_indicator_map']} links, "
              f"{counts['threshold_rule']} threshold rules\n")

        from stage3_review import store
        if store.tables_ready(conn):
            n = len(store.decision_log(conn))
            fwd = len(store.accepted_for_thresholds(conn))
            w(f"  [OK]   Stage 3 tables ready: {n} decision(s), {fwd} queued for Stage 4\n")
        else:
            ok = False
            w("  [FAIL] Stage 3 review tables missing. Run:  python main.py setup\n")

        from stage4_thresholds import store as tstore
        if tstore.tables_ready(conn):
            props = tstore.get_proposals(conn)
            proposed = sum(1 for p in props if p["status"] == "proposed")
            blocked = sum(1 for p in props if p["status"] == "blocked")
            w(f"  [OK]   Stage 4 tables ready: {proposed} proposed, {blocked} blocked "
              f"threshold(s)\n")
            cur.execute("SELECT COUNT(*) n FROM indicator_observation")
            n_obs = cur.fetchone()["n"]
            if n_obs == 0:
                w("  [INFO] indicator_observation is EMPTY, so the statistical route will\n"
                  "         correctly refuse rather than invent history. Populating it is\n"
                  "         Stage 6. Binding and zero-tolerance routes work without it.\n")
            else:
                w(f"  [OK]   {n_obs} measured observation(s) available for statistics\n")
        else:
            ok = False
            w("  [FAIL] Stage 4 threshold tables missing. Run:  python main.py setup\n")

        # --- id/type conflicts: expected, not a failure ---
        from stage2_search import dq
        if "indicator" in tables:
            w(f"  [INFO] {len(dq.find_type_conflicts(conn))} of {counts.get('indicator', '?')} "
              "indicators have an id that contradicts their type (known data issue)\n")
    finally:
        conn.close()

    # --- duplicate verdicts: absence degrades warnings silently, so say so ---
    from stage2_search import dedupe
    verdicts = dedupe.load_scan_verdicts()
    if verdicts:
        w(f"  [OK]   Duplicate verdicts on file: {len(verdicts)} adjudicated pair(s)\n")
    else:
        w("  [WARN] No adjudicated duplicate verdicts. Overlap warnings will fall back\n"
          "         to a weaker wording check. Fix with:  python main.py dedupe\n")

    # --- REST API authentication: only matters if the API is served, but silence here is
    #     how an open API reaches a network. Not a [FAIL] because the CLI does not need it.
    if os.environ.get("API_KEYS", "").strip():
        n_keys = len([e for e in os.environ["API_KEYS"].split(",") if e.strip()])
        w(f"  [OK]   REST API authentication enabled ({n_keys} API key(s)). Reviewer names\n"
          "         are taken from the key, not the request body.\n")
    else:
        w("  [WARN] API_KEYS is not set. If you serve the REST API it will be OPEN, and\n"
          "         decisions will be recorded as 'anonymous'. Fine for a localhost demo;\n"
          "         set API_KEYS in .env before exposing it to anyone else.\n")

    bar = ranking_settings()
    w(f"  [INFO] Quality bar: score >= {bar.min_score:g} AND within "
      f"{bar.relative_drop:g} points of the top candidate\n")
    w(LINE + "\n")
    w("All good - run 'python main.py review'.\n" if ok else
      "Fix the [FAIL] lines above first.\n")
    return 0 if ok else 1


def cmd_status(argv):
    """Stage and task status straight from steps.json - the tracker is the source of truth."""
    import json
    path = os.path.join(ROOT, "steps.json")
    if not os.path.exists(path):
        w("steps.json not found.\n")
        return 1
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)

    w("\n" + LINE + "\n  PROJECT STATUS\n" + LINE + "\n")
    w(f'  {data["core_principle"]}\n')
    w(f'  tracker last updated: {data["last_updated"]}\n\n')
    verbose = "-v" in argv or "--verbose" in argv
    for stage in data["stages"]:
        tally = {}
        for t in stage["tasks"]:
            tally[t["status"]] = tally.get(t["status"], 0) + 1
        breakdown = "  ".join(f"{k} {v}" for k, v in sorted(tally.items()))
        w(f'  {stage["id"]:<9} {stage["status"]:<12} {stage["name"][:44]:<46} {breakdown}\n')
        if verbose:
            for t in stage["tasks"]:
                w(f'      {t["id"]:<6} {t["status"]:<20} {t["description"][:78]}\n')
    if not verbose:
        w("\n  (add -v for every task)\n")
    return 0


# ------------------------------------------------------------------ menu
MENU = [
    ("1", "Review a risk", "Stage 2 + 3 - the main flow. Shortlist, then you decide. RECORDS.",
     cmd_review),
    ("2", "Quick search", "Stage 2 only - prints a shortlist. Records nothing.", cmd_search),
    ("3", "What's approved", "Accepted indicators queued for Stage 4.", cmd_forward),
    ("4", "Decision history", "Every decision including rejections.", cmd_log),
    ("t", "Choose thresholds", "Stage 4 - see the options with numbers, pick one, set a "
     "frequency. RECORDS.", cmd_thresholds),
    ("v", "Record a value", "Stage 6 - enter this period's measured value. RECORDS.",
     cmd_record),
    ("a", "Approve a threshold", "Stage 5 - sign-off. RECORDS.", cmd_signoff),
    ("r", "Breach register", "Every Red, who must act, what is open.", cmd_breaches),
    ("k", "Tracking table", "Risk / indicator / threshold / recorded values / status.",
     cmd_track),
    ("5", "ID/type conflicts", "Indicators whose id contradicts their real type.", cmd_dq),
    ("6", "Duplicate scan", "Find near-duplicate indicators. USES AI, ~1 min.", cmd_dedupe),
    ("7", "Demo workbook", "6 examples, 4 sheets. USES AI, a few minutes.", cmd_demo),
    ("8", "Overview workbook", "Implementation reference, 10 sheets. Free.", cmd_overview),
    ("p", "Documentation PDFs", "Render Docs/*.md as blue-and-white PDFs. Free.", cmd_pdfs),
    ("b", "Business pack", "Word overview + one-sheet workbook. Free.", cmd_business),
    ("9", "Health check", "Is everything wired up correctly?", cmd_doctor),
    ("s", "Project status", "Stage/task status from steps.json.", cmd_status),
    ("x", "Run tests", "The automated suite. Offline, instant, free.", cmd_test),
]

# The menu is dispatched through a dict, so a repeated key silently made one option
# unreachable - "Documentation PDFs" and "Health check" both sat on "9" and only the health
# check ever ran. Asserted at import so the next duplicate is a startup error, not a
# feature that quietly does not exist.
_duplicate_hotkeys = sorted({k for k, *_ in MENU if [x for x, *_ in MENU].count(k) > 1})
assert not _duplicate_hotkeys, f"duplicate menu hotkey(s): {_duplicate_hotkeys}"


def _headline():
    """One-line state summary. Never fatal - the menu must open even with the DB down."""
    try:
        from core import db as dbmod
        from stage3_review import store
        conn = dbmod.connect()
        try:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) n FROM indicator")
            n_ind = cur.fetchone()["n"]
            if store.tables_ready(conn):
                n_dec = len(store.decision_log(conn))
                n_fwd = len(store.accepted_for_thresholds(conn))
                stage3 = f"{n_dec} decision(s), {n_fwd} queued for Stage 4"
            else:
                stage3 = "review tables MISSING - run option 9, then 'setup'"
        finally:
            conn.close()
        return f"  {n_ind} indicators loaded  ·  {stage3}\n"
    except Exception as exc:                               # noqa: BLE001
        return (f"  Database unreachable ({type(exc).__name__}). "
                "Run option 9 (health check).\n")


def menu():
    w("\n" + LINE + "\n")
    w("  CIB STRM - AI Agent for Indicator Identification\n")
    w("  AI recommends. Rules calculate. Data proves. Humans approve.\n")
    w(LINE + "\n")
    w(_headline())
    w(f"  Model: {llm_settings().model}\n")
    w(LINE + "\n\n")
    for key, title, blurb, _ in MENU:
        w(f"   {key}  {title:<20} {blurb}\n")
    w(f"   0  {'Quit':<20}\n")
    w("\n  Or just type a risk in plain English to start reviewing it.\n")

    handlers = {key: fn for key, _, _, fn in MENU}
    while True:
        try:
            choice = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            w("\nBye.\n")
            return 0
        if not choice:
            continue
        if choice in ("0", "q", "quit", "exit"):
            w("Bye.\n")
            return 0
        if choice in handlers:
            fn = handlers[choice]
            # option 2 needs a risk; ask for it rather than printing usage
            if fn is cmd_search:
                risk = input("Risk to search for > ").strip()
                if not risk:
                    continue
                fn([risk, "--show-weak"])
            else:
                fn([])
            w("\n(back at the menu - type a number, a risk, or 0 to quit)\n")
            continue
        # anything else is treated as a risk to review
        cmd_review(["--risk", choice])
        w("\n(back at the menu)\n")


# ------------------------------------------------------------------ dispatch
def cmd_guided(argv):
    """The guided session - what `python main.py` with no arguments now does."""
    import flow
    reviewer = None
    if "--reviewer" in argv:
        i = argv.index("--reviewer")
        if i + 1 < len(argv):
            reviewer = argv[i + 1]
    return flow.run(reviewer=reviewer)


def cmd_app(argv):
    """Launch the demonstration application."""
    import subprocess

    w("\nStarting the demonstration application...\n")
    w("  It opens at http://localhost:8501 and reads the same database this CLI does.\n")
    w("  Stop it with Ctrl+C.\n\n")
    return subprocess.call([sys.executable, "-m", "streamlit", "run",
                            os.path.join(ROOT, "app.py")] + list(argv))


def cmd_demo_script(argv):
    """Build the presenter's screen-by-screen script for the application.

    Generated from the LIVE database, because the one document that cannot afford to be
    stale is the one somebody is reading aloud in front of an audience: if it says to pick
    an indicator the queue no longer holds, the demo stops in the worst possible place.

    `--reset` removes only the observation and breach the script tells you to create. It
    deliberately leaves decisions, thresholds and approvals alone - those are governance
    records, and a convenience flag that swept them up would be the most dangerous switch
    in the project.
    """
    from reports import demo_script

    if "--reset" in argv:
        w("\nUndoing the demonstration's recorded value and breach:\n")
        demo_script.reset()
        return 0
    w("\nBuilding the demonstration script from the live database...\n")
    path = demo_script.build()
    w("  %-44s %d KB\n" % (os.path.relpath(path, ROOT), os.path.getsize(path) // 1024))
    w("\nEvery figure, and every value it tells you to type, was read from the database\n"
      "just now. Regenerate it after any run that changes the data.\n")
    return 0


COMMANDS = {
    "review": cmd_review, "search": cmd_search, "forward": cmd_forward, "log": cmd_log,
    "thresholds": cmd_thresholds, "record": cmd_record, "track": cmd_track,
    "dq": cmd_dq, "dedupe": cmd_dedupe, "demo": cmd_demo, "overview": cmd_overview,
    "doctor": cmd_doctor, "setup": cmd_setup, "init-db": cmd_init_db,
    "status": cmd_status, "test": cmd_test, "tests": cmd_test,
    "campaign": cmd_campaign, "business": cmd_business,
    "revalidate": cmd_revalidate, "signoff": cmd_signoff,
    "breaches": cmd_breaches, "breach": cmd_breaches,
    # the demonstration application and the script for presenting it
    "app": cmd_app, "demo-script": cmd_demo_script,
    # `guided` is the default; `panel` is the old flat menu, kept because it is a faster
    # way to reach one specific tool once you already know the pipeline
    "pdfs": cmd_pdfs,
    "guided": cmd_guided, "panel": lambda a: menu(), "menu": lambda a: menu(),
}


def main():
    argv = sys.argv[1:]
    if not argv:
        return cmd_guided([])
    cmd, rest = argv[0], argv[1:]
    if cmd in ("-h", "--help", "help"):
        w(__doc__ + "\n")
        return 0
    if cmd not in COMMANDS:
        w(f"Unknown command: {cmd}\n\n")
        w(f"Try one of: {', '.join(sorted(COMMANDS))}\n")
        w("Or run 'python main.py' with no arguments for the menu.\n")
        return 2
    return COMMANDS[cmd](rest)


if __name__ == "__main__":
    sys.exit(main() or 0)
