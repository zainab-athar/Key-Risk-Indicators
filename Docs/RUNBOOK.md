# Runbook — setup, daily use, troubleshooting

Companion documents: **[IMPLEMENTATION.md](IMPLEMENTATION.md)** (architecture, schema,
diagrams) · **[API.md](API.md)** (endpoints + curl)

---

## 1. Setup on a fresh machine

**Prerequisites:** Python 3.11+, MySQL 8 running locally, an OpenRouter API key.

```powershell
cd UC-33-code
python -m pip install -r requirements.txt

Copy-Item .env.example .env
# then edit .env and set the two required values:
#   OPENROUTER_API_KEY=sk-or-v1-...      https://openrouter.ai/keys
#   KRI_DB_PASS=...                       your local MySQL root password
```

### Build the database — ONE command

```powershell
python main.py init-db
```

That does all four steps in the right order, reporting each one:

1. creates the library schema (10 tables, and the `kri_system` database itself)
2. loads `Data/KRI_System_Working_Set.xlsx` and parses the thresholds
3. creates the review and threshold tables (additive)
4. verifies the counts

Expect **taxonomy 207 · risk 201 · indicator 80 · risk_indicator_map 251 ·
threshold_rule 327**.

It finds the workbook in `Data/` automatically, or takes a path:
`python main.py init-db "some/other/workbook.xlsx"`.

> ⚠️ `init-db` **reloads the library**, which drops and recreates `indicator` with
> foreign-key checks off. If review decisions or threshold proposals already exist they
> reference that table, so the command counts what is at risk and makes you type `INIT`
> first. **If the database is already loaded and you only want the working tables, run
> `python main.py setup` instead** — that is additive and cannot lose anything.

### Build the duplicate verdicts

```powershell
python main.py dedupe
```

⚠️ Uses the model, ~1 minute. Worth doing once at setup: the output
(`exports/dq_indicator_duplicates.csv`) is **read at runtime** by the overlap check, and
without it warnings fall back to a weaker wording-only comparison.

### Confirm it all worked

```powershell
$env:PYTHONIOENCODING = "utf-8"
python main.py doctor
```

Expect all `[OK]`. The two `[INFO]` lines (43 id/type conflicts, the quality-bar settings)
are expected findings, not problems.

---

## 2. Daily use — one command

```powershell
python main.py
```

That is the whole interface. It opens with a plain-English state summary, suggests the next
step, and **Enter** takes it.

```
  WHERE YOU ARE
    Indicator library      80 indicators, ready
    Risks you've reviewed  3 session(s), 16 decision(s)
    Indicators accepted    6
    Thresholds set         6   <-- 1 still need one
    Values recorded        9

  SUGGESTED NEXT STEP
    1 accepted indicator(s) still need a threshold: IAM-KRI-002

   1  Start a new risk          describe it, pick indicators, set thresholds
   2  Set thresholds            for indicators you've already accepted
   3  Record this period's values
   4  Show the tracking table   risk / indicator / threshold / value / status
   5  Look something up         history, past decisions, explanations
   s  Set up / repair tables    safe, additive
   c  Full system check
   0  Quit
```

The steps **chain**: finish a risk and it offers to set thresholds for what you just
accepted, then to record their first values. Option `5` is everything read-only — safe to
browse mid-session.

### Inside a risk review

| At the accept prompt | Means |
|---|---|
| `1 3` | accept those two |
| `all` | every **recommended** candidate — *not* the held-back ones |
| `all w1` | every recommended, **plus** held-back #1 |
| `none` | accept nothing |
| `d 2` | full detail on candidate 2 (`d w1` for a held-back one) |
| `?` · `skip` · `quit` | help · drop this risk · leave |

Then for each one not accepted: `r` reject · `e` defer (request more evidence) · `a` accept
after all. **No default — you must type a letter.** Accepting a held-back candidate requires
a written reason.

### Inside a threshold choice

You see every option its data supports **with the actual numbers**, pick one by number, then
confirm how often the value will be recorded. `s` skips an indicator, `q` stops.

---

## 3. Individual commands

Useful for scripting, capturing output, or jumping straight to one tool.

| Command | Does | Cost |
|---|---|---|
| `python main.py doctor` | health check — run this first if anything misbehaves | instant |
| `python main.py init-db` | **first run** — build the whole database from the workbook | ~10s |
| `python main.py setup` | create/repair the review + threshold tables only (additive) | instant |
| `python main.py status` `-v` | stage/task progress from `steps.json` | instant |
| `python main.py search "<risk>"` `--show-weak` | shortlist only, records nothing | AI, ~20s |
| `python main.py review` | shortlist + decisions, **records** | AI, ~20s per risk |
| `python main.py forward` / `log` | the threshold queue / every decision | instant |
| `python main.py thresholds` | choose thresholds interactively, **records** | AI on the statistical route |
| `python main.py thresholds --explain` | the four routes + the method catalogue | instant |
| `python main.py thresholds --list` | thresholds chosen so far (+ CSV) | instant |
| `python main.py thresholds --indicator X --dry-run` | derive for one, record nothing | varies |
| `python main.py thresholds --demo-calc "12,15,9,…"` | prove the arithmetic on a series | instant |
| `python main.py record` | enter measured values | instant |
| `python main.py track` `--history X` | the tracking table / one indicator's trend | instant |
| `python main.py dq` | the 43 id/type conflicts (+ CSV) | instant |
| `python main.py dedupe` `--no-llm` | duplicate scan / free wording-only pass | AI, ~1 min |
| `python main.py overview` | the implementation workbook | instant |
| `python main.py pdfs` | render this and the other documents as PDFs | instant |
| `python main.py demo` | the 6-example demonstration workbook | AI, ~3–5 min |
| `python main.py panel` | the old flat menu | — |

Flags pass straight through: `python main.py review --reviewer "A. Khan" --top 5`.

Individual modules run directly too: `python -m stage2_search.dedupe`,
`python -m stage0_data.verify`.

### Reloading the library from source

```powershell
python main.py init-db            # schema + load + working tables + verify
```

Or the individual steps, if you want them separately:

```powershell
python -m stage0_data.run_sql stage0_data/01_schema.sql
python -m stage0_data.load_data "Data/KRI_System_Working_Set.xlsx"
python -m stage0_data.verify
python -m stage0_data.export_data        # dump every table to exports/*.csv
```

All of these read `.env` through `core/config.py`, so nothing needs exporting first.

---

## 4. The REST API

```powershell
python -m uvicorn api:app --reload --port 8000
curl.exe http://localhost:8000/api/health
```

Docs at **http://localhost:8000/docs**. All 18 endpoints with copy-paste commands:
**[API.md](API.md)**.

---

## 5. A demonstration script

Run these in order; each shows one thing worth showing.

```powershell
python main.py doctor                                            # everything wired
python main.py dq                                                # 43 conflicts in the source data
python main.py thresholds --indicator IAM-KRI-002 --dry-run       # catches a REAL contradiction
python main.py thresholds --demo-calc "12,15,9,22,11,14,18,10,13,16,12,19"   # the numbers aren't the AI's
python main.py track                                             # the whole chain in one table
```

Then live, in the guided session, type these two risks:

```
vendors keep having access after their contract ends
```
→ finds `IAM-RAI-020` *"Third-party accounts past expiry"* with **no shared keywords**.

```
relationship managers may be mis-selling investment products to hit sales targets
```
→ **NO GOOD MATCH.** The library holds no conduct indicators, so refusing is correct.

**If you only show three things:** the `IAM-KRI-002` contradiction, the calculator, and the
abstention. Those make the governance case better than any explanation.

---

## 6. Configuration

Everything lives in `.env`. Only two values are required.

| Variable | Default | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | — | **required** |
| `KRI_DB_PASS` | — | **required** |
| `KRI_DB_HOST` / `PORT` / `USER` / `NAME` | `127.0.0.1` / `3306` / `root` / `kri_system` | connection |
| `OPENROUTER_MODEL` | `anthropic/claude-sonnet-4.5` | `…opus-4.8` for quality, `…haiku-4.5` for speed |
| `INDICATOR_MIN_SCORE` | `70` | quality-bar floor |
| `INDICATOR_RELATIVE_DROP` | `20` | max points below the top candidate |
| `DEDUPE_NOMINATE_THRESHOLD` | `0.25` | scan bar for model adjudication |
| `DEDUPE_SHORTLIST_THRESHOLD` | `0.25` | live bar for unjudged pairs — keep ≤ nominate |
| `DEDUPE_MAX_PAIRS` | `40` | cost guard per scan |
| `API_SEARCH_CACHE_TTL` | `3600` | seconds a `search_id` stays valid |
| `API_ENABLE_DOCS` | `true` | serve `/docs` |
| `API_CORS_ORIGINS` | `*` | comma-separated |
| `API_ROOT_PATH` | — | sub-path behind a reverse proxy |

Full list with commentary in `.env.example`.

### Seeing the abstention path on demand

```powershell
$env:INDICATOR_MIN_SCORE=97
python main.py search "we are not detecting attacks in our cloud logs"
Remove-Item Env:\INDICATOR_MIN_SCORE
```

Raising the floor above the top score forces the quality bar to abstain.

---

## 7. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `No module named pymysql` / `fastapi` | `python -m pip install -r requirements.txt` |
| `No LLM API key found` | `OPENROUTER_API_KEY` missing from `.env` — or `.env` is not beside `main.py` |
| DB connection error | MySQL not running, or `KRI_DB_PASS` wrong. `python main.py doctor` says which |
| `Stage 3/4 tables not found` | `python main.py setup` |
| Garbled characters | `$env:PYTHONIOENCODING = "utf-8"` |
| `PermissionError` writing a workbook | the `.xlsx` is open in Excel. It saves as `_v2` rather than failing |
| Duplicate scan nominates 0 pairs | the threshold drifted above the library's range. Check the distribution line it prints, then `--threshold 0.22` |
| Overlap warnings look weak (`SUSPECTED` only) | `exports/dq_indicator_duplicates.csv` is missing. `python main.py dedupe` |
| API returns 503 `setup_required` | working tables missing. `python main.py setup` |
| API `search_id` unknown or expired | shortlists are cached ~1 hour and **do not survive a server restart**. Re-run `POST /api/search` |
| API changes not taking effect | uvicorn failed to bind and the old process is still serving. Check the log for `error while attempting to bind` |
| A threshold keeps reappearing as "needs one" | its mandated threshold fails validation, so nothing was chosen. Use the **manual entry** option with the contradiction resolved, and raise the source-data defect |

---

## 8. Things that will surprise you

**The AI is not asked about thresholds for 65 of 80 indicators.** 35 are mandated by an SLA,
regulation or Board appetite (copied verbatim); 30 are zero-tolerance (red on the first
event, never averaged). Only 15 reach the statistical route — and even there the model names
a *method*, never a number.

**The statistical route will refuse.** `indicator_observation` starts empty and nothing
fabricates a measurement, so those 15 have no history to compute from. Use **manual entry**
to set a starting threshold, begin recording, and the tracking table tells you when a
statistical re-base becomes possible.

**Scores and wording shift between runs.** The model is not deterministic. What *is* stable —
because it is enforced in code — is the banding, the `!` conflict flags, the abstention and
every computed number.

**Nothing is active.** No threshold is signed off, no breach is notified, nobody is alerted.
Every output is a recommendation awaiting a human. Sign-off is Stage 5, which does not exist
yet.
