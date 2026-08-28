# Command reference

**UC-33 · AI Agent for Indicator Identification & Threshold Recommendation**
Every command, every flag, every endpoint · 17 August 2026

> *AI recommends. Rules calculate. Data proves. Humans approve.*

**24 CLI commands · 18 API operations across 17 paths.** Everything routes through
`main.py`, so there is no folder to remember.

If you only learn one command: **`python main.py`**. It shows where you are, suggests the
next step, and chains the steps together.

---

## 1. First run on a fresh machine

Four commands, in this order.

```powershell
python -m pip install -r requirements.txt

Copy-Item .env.example .env
#   then set two values in .env:
#     OPENROUTER_API_KEY=sk-or-v1-...      from https://openrouter.ai/keys
#     KRI_DB_PASS=...                       your local MySQL password

python main.py init-db      # schema + load + working tables + verify, ~10s
python main.py dedupe       # duplicate verdicts (uses the model, ~1 min)
```

Then confirm:

```powershell
python main.py test         # 371 assertions - proves the logic, needs no database
python main.py doctor       # proves the wiring - database, model key, loaded library
```

`test` first is deliberate: it needs nothing but the packages above, so it tells a broken
**install** apart from a broken **database** before you start guessing.

> **If MySQL already has `kri_system` loaded**, skip `init-db` and run `python main.py setup`
> instead — that only adds the working tables and cannot lose data.
>
> **Garbled characters?** `$env:PYTHONIOENCODING = "utf-8"`

---

## 2. Daily use

```powershell
python main.py                   # THE GUIDED SESSION - start here
```

It reads the current state, tells you the suggested next step, and lets you press Enter to
take it. Everything below is reachable from inside it; the individual commands exist for
scripting, for capturing output, and for jumping straight to one tool.

| Command | Does | Records? | Cost |
|---|---|---|---|
| `python main.py` | guided session — the normal way in | via the steps | — |
| `python main.py review` | Stage 2+3: shortlist a risk, then rule on each candidate | **yes** | AI, ~20s per risk |
| `python main.py search "<risk>"` | Stage 2 only: print a shortlist | no | AI, ~20s |
| `python main.py thresholds` | Stage 4: see options with real numbers, choose one, set a recording frequency | **yes** | AI on the statistical route |
| `python main.py signoff` | **Stage 5**: approve a chosen threshold so it becomes an effective-dated, versioned rule with a named approver (`--list`, `--explain`, `--withdraw`) | **yes** | free |
| `python main.py signoff --gaps` | what each waiting threshold still needs, split into fields the system can derive and fields only a risk owner can answer | no | free |
| `python main.py signoff --supply-only --indicator ID --residual-risk "..." --second-line "..."` | supply the two owner-decision fields without approving anything | **yes** | free |
| `python main.py breaches` | the **breach register**: every Red, who must act, what is outstanding, and whether they were told (`--scan`, `--ack`, `--close`, `--all`) | **yes** | free |
| `python main.py breaches --notify` | attempt delivery for every breach awaiting one and record the outcome; `--dry-run` shows the recipients and sends nothing | **yes** | free |
| `python -m tests.teardown` | remove everything the test campaign created from the governance tables | **yes** | free |
| `python main.py revalidate` | re-test every current threshold against today's rules (`--apply` to withdraw those that now fail) | with `--apply` | free |
| `python main.py record` | Stage 6: enter this period's measured value | **yes** | free |
| `python main.py track` | the tracking table: risk / indicator / threshold / value / status | no | free |
| `python main.py forward` | accepted indicators queued for a threshold | no | free |
| `python main.py log` | every decision, **including rejections** | no | free |
| `python main.py dq` | the 43 indicators whose id contradicts their type | no | free |
| `python main.py dedupe` | scan the library for near-duplicates | writes a CSV | AI, ~1 min |
| `python main.py status` | stage and task progress from `steps.json` | no | free |
| `python main.py doctor` | health check — run this first if anything misbehaves | no | free |
| `python main.py test` | the automated suite - 300 offline assertions | no | free |
| `python main.py campaign` | the **full test campaign** - 126 checks across 15 perspectives against the real deployment: CLI, live database, HTTP server, model provider | writes result files | minutes; makes model calls |
| `python main.py setup` | create/repair the review + threshold tables (additive) | schema only | free |
| `python main.py init-db` | **first run** — build everything from the workbook | rebuilds Stage 0 | free |
| `python main.py overview` | the 10-sheet implementation workbook | writes `.xlsx` | free |
| `python main.py demo` | the demonstration workbook, 6 worked examples | writes `.xlsx` | AI, a few min |
| `python main.py pdfs` | render `Docs/*.md` as blue-and-white PDFs | writes PDFs | free |
| `python main.py panel` | the old flat menu, if you prefer it | — | — |

`guided` and `menu` are aliases for `python main.py` and `panel`. `tests` is an alias for
`test`.

---

## 3. Flags

Anything after the command is passed straight through to the stage that owns it, so the
underlying flags all work through `main.py`.

### `review` — Stage 2 + 3

```powershell
python main.py review --reviewer "A. Khan"      # skip the name prompt
python main.py review --top 5                   # max candidates per risk (default 8)
python main.py review --risk "IAM-RSK-004"      # go straight to one risk
python main.py review --show-forward            # what is queued for Stage 4, then exit
python main.py review --log                     # the decision log, then exit
```

### `search` — Stage 2 only

```powershell
python main.py search "vendors keep access after their contract ends"
python main.py search "IAM-RSK-004"             # an existing Risk ID works too
python main.py search "<risk>" --top 5          # max candidates (default 10)
python main.py search "<risk>" --show-weak      # also show what the quality bar held back
```

### `thresholds` — Stage 4

```powershell
python main.py thresholds                       # work through the queue interactively
python main.py thresholds --indicator IAM-KRI-001
python main.py thresholds --list                # thresholds recorded so far
python main.py thresholds --explain             # how the four routes are chosen
python main.py thresholds --dry-run             # derive and print, record NOTHING
python main.py thresholds --limit 3             # cap how many queued items to do
python main.py thresholds --created-by "A. Khan"
python main.py thresholds --auto                # accept the recommended option without asking

# Prove the arithmetic on any series you like - no model call, nothing stored
python main.py thresholds --demo-calc "12,15,9,22,11,14,18,10,13,16,12,19"
```

### `record` / `track` — Stage 6

```powershell
python main.py record                           # prompts for each due indicator
python main.py record --indicator IAM-KRI-001   # just one
python main.py record --period 2026-07-31       # period end (default today)
python main.py record --recorded-by "A. Khan"
python main.py track                            # the tracking table
python main.py track --history IAM-KRI-001      # recorded values for one indicator
python main.py track --no-export                # skip writing the CSV
```

### `dedupe` — duplicate detection

```powershell
python main.py dedupe                           # nominate + adjudicate (uses the model)
python main.py dedupe --threshold 0.22          # lower bar = more pairs nominated
python main.py dedupe --no-llm                  # wording-only, writes to a SEPARATE file
```

`--no-llm` deliberately writes elsewhere: a nomination-only run must never overwrite real
adjudicated verdicts, because the live overlap warnings read that file and would silently
downgrade to the weaker check.

### `test` / `status`

```powershell
python main.py test                             # 371 assertions, ~0.3s
python main.py test -v                          # name each test as it runs

python main.py campaign                         # the FULL campaign: 109 checks, 13 perspectives
python main.py campaign --no-ai                 # skip the model-backed checks
python main.py campaign --no-api                # skip the checks that start a server
python -m reports.test_report                   # regenerate TEST_RESULTS.md + TEST_SUMMARY.md
python main.py status                           # per-stage counts
python main.py status -v                        # every task
```

### Running a stage module directly

Equivalent to the above; useful in a script where you do not want `main.py`'s dispatch.

```powershell
python -m stage0_data.run_sql stage0_data/01_schema.sql
python -m stage0_data.load_data "Data/KRI_System_Working_Set.xlsx"
python -m stage0_data.verify                    # EXITS NON-ZERO if the load is untrustworthy
python -m stage0_data.export_data               # write the reference CSVs
python -m unittest discover -s tests -v         # the suite directly
python -m unittest tests.test_calculator -v     # one module
```

---

## 4. The flat menu

`python main.py panel` — every tool on one screen. Type the key.

| Key | Option | Key | Option |
|---|---|---|---|
| `1` | Review a risk (Stage 2+3, **records**) | `6` | Duplicate scan (uses AI) |
| `2` | Quick search (records nothing) | `7` | Demo workbook (uses AI) |
| `3` | What's approved | `8` | Overview workbook |
| `4` | Decision history | `p` | Documentation PDFs |
| `t` | Choose thresholds (**records**) | `9` | Health check |
| `v` | Record a value (**records**) | `s` | Project status |
| `k` | Tracking table | `x` | Run tests |
| `5` | ID/type conflicts | `0` | Quit |

You can also just type a risk in plain English to start reviewing it.

---

## 5. The REST API

### Start it

```powershell
python -m uvicorn api:app --reload --port 8000
```

**One worker process — never `--workers 4`.** The `search_id` cache and the rate-limit
counters live in the process, so a review can land on a worker that never saw its own
search. It fails *intermittently*, which is the expensive kind. See RUNBOOK §4a.

Interactive docs — a browser UI that runs any endpoint without curl:
**http://localhost:8000/docs**

### Authenticate

Set in `.env`, as comma-separated `key:principal` pairs:

```
API_KEYS=k-a1b2c3d4e5f6:a.khan,k-f6g7h8i9j0k1:z.athar
```

```powershell
# generate a key
python -c "import secrets; print('k-'+secrets.token_hex(12))"
```

Then send it on every call except `/api/health`:

```powershell
curl.exe -H "X-API-Key: k-a1b2c3d4e5f6" http://localhost:8000/api/indicators
```

Or once per PowerShell session:

```powershell
$H = @{ "X-API-Key" = "k-a1b2c3d4e5f6"; "Content-Type" = "application/json" }
Invoke-RestMethod http://localhost:8000/api/indicators -Headers $H
```

**The principal is what gets recorded.** `reviewer` on `POST /api/reviews` and `chosen_by`
on `POST /api/thresholds` are **ignored** when a key is presented — the audit trail carries
the key's principal instead.

**With `API_KEYS` unset the API runs open.** Every command below then works without the
header; decisions are attributed to `anonymous`. Fine for a localhost demo, nowhere else.

### All 18 operations

| # | Method | Path | Does |
|---|---|---|---|
| 1 | `GET` | `/api/health` | is every collaborator reachable — **the only open route** |
| 2 | `GET` | `/api/status` | stage and task progress |
| 3 | `GET` | `/api/indicators` | list the library (`indicator_type`, `department`, `search`) |
| 4 | `GET` | `/api/indicators/{id}` | one indicator in full, with its parsed threshold rules |
| 5 | `GET` | `/api/data-quality/id-type-conflicts` | the 43 id/type conflicts |
| 6 | `GET` | `/api/duplicates` | verdicts already on file — no model calls |
| 7 | `POST` | `/api/duplicates/scan` | scan for near-duplicates — **rate limited** |
| 8 | `POST` | `/api/search` | rank the library against a risk — **rate limited** |
| 9 | `POST` | `/api/reviews` | record accept / reject / defer decisions |
| 10 | `GET` | `/api/reviews/decisions` | every decision, including rejections (`limit`) |
| 11 | `GET` | `/api/reviews/accepted` | accepted indicators queued for a threshold (`risk_id`) |
| 12 | `GET` | `/api/thresholds/options/{id}` | every option for one indicator, with computed numbers |
| 13 | `POST` | `/api/thresholds` | choose a threshold |
| 14 | `GET` | `/api/thresholds` | thresholds chosen so far (`indicator_id`, `include_alternatives`) |
| 15 | `POST` | `/api/thresholds/calculate` | run the calculator on a supplied series |
| 16 | `POST` | `/api/observations` | record a measured value for one period |
| 17 | `GET` | `/api/observations/{id}` | recorded history (`limit`) |
| 18 | `GET` | `/api/tracking` | the tracking table, worst first |

`GET` and `POST` on `/api/thresholds` are two operations on one path — hence 18 across 17.

### Read-only calls

```powershell
curl.exe http://localhost:8000/api/health
curl.exe http://localhost:8000/api/status
curl.exe "http://localhost:8000/api/status?include_tasks=true"

curl.exe http://localhost:8000/api/indicators
curl.exe "http://localhost:8000/api/indicators?indicator_type=KRI"
curl.exe "http://localhost:8000/api/indicators?department=Identity"
curl.exe "http://localhost:8000/api/indicators?search=privileged"
curl.exe http://localhost:8000/api/indicators/IAM-KRI-001

curl.exe http://localhost:8000/api/data-quality/id-type-conflicts
curl.exe http://localhost:8000/api/duplicates

curl.exe http://localhost:8000/api/reviews/decisions
curl.exe "http://localhost:8000/api/reviews/decisions?limit=20"
curl.exe http://localhost:8000/api/reviews/accepted
curl.exe "http://localhost:8000/api/reviews/accepted?risk_id=IAM-RSK-004"

curl.exe http://localhost:8000/api/thresholds
curl.exe "http://localhost:8000/api/thresholds?include_alternatives=true"
curl.exe "http://localhost:8000/api/thresholds?indicator_id=IAM-RAI-020"
curl.exe http://localhost:8000/api/thresholds/options/IAM-RAI-020

curl.exe http://localhost:8000/api/observations/SOC-KRI-006
curl.exe "http://localhost:8000/api/observations/SOC-KRI-006?limit=5"
curl.exe http://localhost:8000/api/tracking
```

### The full pipeline over HTTP

Escaping JSON for `curl.exe` on Windows is painful, so the pipeline is shown in PowerShell —
which is also how you would script it.

`reviewer` is included below so these work on an **open** server. Once `API_KEYS` is set it
is ignored and the key's principal is recorded instead, so you can drop it — but leaving it in
is harmless either way, which is why it is shown.

```powershell
$H = @{ "Content-Type" = "application/json" }        # add "X-API-Key" = "..." if set
$API = "http://localhost:8000/api"
$ME  = "A. Khan"                                     # ignored when authenticated

# 1. SEARCH - keep the search_id
$s = Invoke-RestMethod "$API/search" -Method Post -Headers $H -Body (@{
    risk  = "vendors keep having access after their contract ends"
    top_k = 5
} | ConvertTo-Json)
$s.search_id
$s.recommended | Format-Table indicator_id, score, name

# 2. REVIEW - every decision stores what the model ACTUALLY said, from the cache
$rev = Invoke-RestMethod "$API/reviews" -Method Post -Headers $H -Body (@{
    search_id = $s.search_id
    reviewer  = $ME
    decisions = @(
        @{ indicator_id = "IAM-RAI-020"; decision = "accepted"; note = "direct match" }
        @{ indicator_id = "IAM-KRI-001"; decision = "rejected"; note = "covered elsewhere" }
    )
} | ConvertTo-Json -Depth 5)
$rev.session_id
$rev.reviewer          # what the audit trail ACTUALLY recorded

# 3. THRESHOLD - see the options, then choose one and set a recording frequency
Invoke-RestMethod "$API/thresholds/options/IAM-RAI-020" -Headers $H
Invoke-RestMethod "$API/thresholds" -Method Post -Headers $H -Body (@{
    indicator_id     = "IAM-RAI-020"
    option_key       = "1"
    chosen_by        = $ME
    record_frequency = "weekly"
} | ConvertTo-Json)

# 4. RECORD a value; it evaluates immediately
Invoke-RestMethod "$API/observations" -Method Post -Headers $H -Body (@{
    indicator_id = "IAM-RAI-020"
    value        = 3
    source       = "IAM dashboard"
} | ConvertTo-Json)

# 5. TRACK
Invoke-RestMethod "$API/tracking" -Headers $H
```

`decision` must be `accepted`, `rejected` or `deferred`. `record_frequency` must be one of
`daily` `weekly` `fortnightly` `monthly` `quarterly` `semiannual` `annual` `per_event`.

A hand-entered threshold — the only route that needs no history. `reason` is **required**:

```powershell
Invoke-RestMethod "$API/thresholds" -Method Post -Headers $H -Body (@{
    indicator_id     = "SOC-KRI-001"
    option_key       = "1"
    chosen_by        = $ME
    record_frequency = "monthly"
    reason           = "interim value from the SOC policy baseline"
    manual           = @{ green_edge = 98; red_edge = 95 }
} | ConvertTo-Json)
```

### The same calls as raw curl

If you need `curl.exe` — for a shell script, or to hand to someone on Linux — the bodies have
to be escaped. Every one of these is a single line; they wrap in this PDF but paste correctly.

```powershell
curl.exe -X POST http://localhost:8000/api/search ^
  -H "Content-Type: application/json" ^
  -d "{\"risk\":\"vendors keep having access after their contract ends\",\"top_k\":5}"

curl.exe -X POST http://localhost:8000/api/reviews ^
  -H "Content-Type: application/json" ^
  -d "{\"search_id\":\"PASTE_SEARCH_ID\",\"decisions\":[{\"indicator_id\":\"IAM-RAI-020\",\"decision\":\"accepted\"}]}"

curl.exe -X POST http://localhost:8000/api/thresholds ^
  -H "Content-Type: application/json" ^
  -d "{\"indicator_id\":\"IAM-RAI-020\",\"option_key\":\"1\",\"record_frequency\":\"weekly\"}"

curl.exe -X POST http://localhost:8000/api/observations ^
  -H "Content-Type: application/json" ^
  -d "{\"indicator_id\":\"IAM-RAI-020\",\"value\":3,\"source\":\"IAM dashboard\"}"
```

The `^` continuations are **cmd.exe** syntax — they work when you run `curl.exe` from a
`.bat` file or `cmd`. In PowerShell use a backtick `` ` `` instead, or just put it all on one
line.

---

## 6. Commands that demonstrate the governance controls

These are the ones worth showing someone. Each proves a claim rather than describing it.

```powershell
# The AI cannot supply a number. Same input -> same output, always, with the derivation
Invoke-RestMethod "$API/thresholds/calculate" -Method Post -Headers $H -Body (@{
    method_code = "mean_sd_12m"
    values      = @(12,15,9,22,11,14,18,10,13,16,12,19)
    direction   = "lower_is_better"
    unit        = "count"
} | ConvertTo-Json)

# ...and it REFUSES rather than computing from too little data -> 422
Invoke-RestMethod "$API/thresholds/calculate" -Method Post -Headers $H -Body (@{
    method_code = "mean_sd_12m"; values = @(12,15,9)
} | ConvertTo-Json)
```

```powershell
# A REAL contradiction in the source data, caught by the validator
python main.py thresholds --indicator IAM-KRI-002 --dry-run

# The 43 id/type conflicts - a governance deliverable, not a bug
python main.py dq
```

```powershell
# THE AGENT ABSTAINS. The library holds no conduct indicators, so refusing is correct
python main.py search "relationship managers may be mis-selling investment products to hit sales targets"

# An id-shaped input that matches nothing is SAID, not analysed as a risk description
python main.py search "IAM-RSK-999"
```

```powershell
# A value its own unit makes impossible -> 422, with a message that says how to fix it
# IAM-KRI-007 is measured in PERCENT, so 250 is not a measurement
Invoke-RestMethod "$API/observations" -Method Post -Headers $H -Body (@{
    indicator_id = "IAM-KRI-007"; value = 250 } | ConvertTo-Json)

# IAM-RAI-020 is a COUNT, so -4 is not one either
Invoke-RestMethod "$API/observations" -Method Post -Headers $H -Body (@{
    indicator_id = "IAM-RAI-020"; value = -4 } | ConvertTo-Json)

# Recording against an indicator with no chosen threshold -> 409
Invoke-RestMethod "$API/observations" -Method Post -Headers $H -Body (@{
    indicator_id = "VMPT-KRI-003"; value = 5 } | ConvertTo-Json)
```

> **Reading the error message in PowerShell.** `Invoke-RestMethod` throws on a 4xx and does
> not print the body, so the message that tells you what to fix is invisible. Use
> **`$_.ErrorDetails.Message`**:
>
> ```powershell
> try { Invoke-RestMethod ... } catch { $_.ErrorDetails.Message }
> # {"error":{"code":"validation_error","message":"a percentage must be between 0 and
> #  100 (got 250) - if this is a ratio rather than a percentage, record it with the
> #  right unit","details":null,"request_id":"8534e4479e62"}}
> ```
>
> Do **not** reach for `$_.Exception.Response.GetResponseStream()` — a common suggestion, and
> on Windows PowerShell 5.1 it returns an **empty string**, because `Invoke-RestMethod` has
> already read the stream to populate `ErrorDetails`. It fails silently, which reads as "the
> API returned no message".
>
> Or use curl with the body in a file, which sidesteps Windows quoting entirely:
>
> ```powershell
> '{"indicator_id":"IAM-KRI-007","value":250}' | Out-File body.json -Encoding ascii -NoNewline
> curl.exe -s -X POST "$API/observations" -H "Content-Type: application/json" --data-binary "@body.json"
> ```

**Accepting a held-back candidate** overrides the quality bar and requires a `note`; an
indicator that was **not in that shortlist at all** is refused outright, because there is no
AI snapshot to record the decision against. Both return `422`.

The held-back ids differ per risk, so take one from the response rather than hardcoding it —
which is also the honest way to demonstrate it:

```powershell
$s.held_back | Format-Table indicator_id, score, band_reason -Wrap

# accepting one WITHOUT a note -> 422, because overriding the bar has to be justified
try { Invoke-RestMethod "$API/reviews" -Method Post -Headers $H -Body (@{
    search_id = $s.search_id; reviewer = $ME
    decisions = @(@{ indicator_id = $s.held_back[0].indicator_id; decision = "accepted" })
} | ConvertTo-Json -Depth 5) } catch { $_.ErrorDetails.Message }

# ...and WITH one, it is recorded, with the override on the record
Invoke-RestMethod "$API/reviews" -Method Post -Headers $H -Body (@{
    search_id = $s.search_id; reviewer = $ME
    decisions = @(@{ indicator_id = $s.held_back[0].indicator_id; decision = "accepted"
                     note = "useful supporting context despite the score" })
} | ConvertTo-Json -Depth 5)

# an id that was never in that shortlist -> 422 whatever you say about it
try { Invoke-RestMethod "$API/reviews" -Method Post -Headers $H -Body (@{
    search_id = $s.search_id; reviewer = $ME
    decisions = @(@{ indicator_id = "BCM-KRI-001"; decision = "accepted"; note = "x" })
} | ConvertTo-Json -Depth 5) } catch { $_.ErrorDetails.Message }
```

### Prove the audit trail cannot be forged

Start the server with `API_KEYS` set, then submit a name the caller has no right to:

```powershell
$env:API_KEYS = "k-demo-alpha:a.khan,k-demo-beta:z.athar"
python -m uvicorn api:app --port 8000
```

```powershell
$H = @{ "X-API-Key" = "k-demo-alpha"; "Content-Type" = "application/json" }
$s = Invoke-RestMethod http://localhost:8000/api/search -Method Post -Headers $H `
     -Body '{"risk":"contractors retain privileged access after their engagement ends"}'
$body = @{ search_id = $s.search_id; reviewer = "THE CHIEF EXECUTIVE"
           decisions = @(@{ indicator_id = $s.recommended[0].indicator_id
                            decision = "accepted" }) } | ConvertTo-Json -Depth 5
(Invoke-RestMethod http://localhost:8000/api/reviews -Method Post -Headers $H -Body $body).reviewer
# -> a.khan     the body value is discarded; the key's principal is what the trail carries
```

```powershell
# No key -> 401 with WWW-Authenticate. Wrong key -> 401, and the key is never echoed back
curl.exe -i http://localhost:8000/api/indicators
curl.exe -i -H "X-API-Key: k-nope" http://localhost:8000/api/indicators

# The rate limit: 31 scans against a limit of 30
1..31 | ForEach-Object {
  curl.exe -s -o NUL -w "$_ -> %{http_code}`n" -X POST `
    "http://localhost:8000/api/duplicates/scan?adjudicate=false" -H "X-API-Key: k-demo-alpha"
}
# 1-30 -> 200, 31 -> 429 with Retry-After. Counted PER PRINCIPAL, so k-demo-beta still works
```

---

## 7. Before pushing

```powershell
python main.py test                # must be 300/300
python main.py doctor              # all [OK]; the API_KEYS [WARN] is expected until set
python -m stage0_data.verify       # must exit 0
python main.py pdfs                # refresh the PDFs if any Docs/*.md changed
```
Before a release, or after any change touching more than one stage, run the full campaign as
well - it exercises what the unit suite deliberately cannot:

```powershell
python main.py campaign            # 109 checks: CLI, database, HTTP, model provider
python -m reports.test_report      # regenerate the two report documents
python main.py pdfs                # render them as PDFs
```

`test` and `campaign` answer different questions and neither substitutes for the other.
`test` is 300 offline assertions over the decision rules and runs in a moment, so it gates
every push. `campaign` starts a server, calls the provider and queries the live database, so
it takes minutes and can be blocked by things outside the code - which is exactly why it is
the one that catches a rejected credential, a stale schema or a missing dependency.


A failing test is a real regression — the suite is offline and deterministic, so there are
no flakes to shrug at.

---

## 8. When something is wrong

| Symptom | Cause and fix |
|---|---|
| `No module named pymysql` / `fastapi` | `python -m pip install -r requirements.txt` |
| `No LLM API key found` | `OPENROUTER_API_KEY` missing from `.env` — or `.env` is not beside `main.py` |
| DB connection error | MySQL not running, or `KRI_DB_PASS` wrong. `python main.py doctor` says which |
| `Stage 3/4 tables not found` | `python main.py setup` |
| Garbled characters | `$env:PYTHONIOENCODING = "utf-8"` |
| `PermissionError` writing a workbook | the `.xlsx` is open in Excel. It saves as `_v2` rather than failing |
| Duplicate scan nominates 0 pairs | the threshold drifted above the library's range. Check the distribution line it prints, then `--threshold 0.22` |
| Overlap warnings only ever say `SUSPECTED` | `exports/dq_indicator_duplicates.csv` is missing. `python main.py dedupe` |
| API returns `503 setup_required` | working tables missing. `python main.py setup` |
| API returns `401` | `API_KEYS` is set and `X-API-Key` is missing or wrong |
| API returns `429` | the per-principal model-call limit. Honour `Retry-After`, or raise `API_MODEL_CALLS_PER_WINDOW` |
| API `search_id` unknown or expired | shortlists are cached ~1 hour and do not survive a restart. Re-run the search. If it happens *intermittently*, you are running more than one worker |
| Decisions recorded as `anonymous` | `API_KEYS` is unset, so the API is open |
| API changes not taking effect | uvicorn failed to bind and the old process is still serving. Check its log for `error while attempting to bind` |
| A threshold keeps reappearing as "needs one" | its mandated threshold fails validation, so nothing was chosen. Use manual entry with the contradiction resolved, and raise the source-data defect |
| `python main.py test` fails | do not push. Offline and deterministic, so it is a real regression |

---

## 9. Companion documents

| Document | Covers |
|---|---|
| `RUNBOOK.md` | setup, daily use, a demo script, troubleshooting, deployment rules |
| `API.md` | every endpoint with request/response shapes and status codes |
| `IMPLEMENTATION.md` | architecture, the pipeline, every table and column, diagrams |
| `CODE_REVIEW_RESPONSE.md` | the code-review response and the defects the test suite exposed |
| `TEST_SUMMARY.md` | the test result for a business reader - two pages |
| `TEST_RESULTS.md` | the full test record - every check, every field |

All are in `Docs/`, with PDFs in `Docs/pdf/` — rebuild with `python main.py pdfs`.

---

Every command in this document was **executed** against a live server and database while it
was written, and the two mistakes that produced were corrected here rather than shipped: the
review examples originally omitted `reviewer` (which fails on an open server), and the
error-reading idiom originally used `GetResponseStream()`, which returns an empty string on
Windows PowerShell 5.1 and reads as "the API sent no message".
