# REST API — endpoints, commands and shapes

**18 operations across 17 paths.** Every command below was run against a live server and its output verified.

Companion documents: **[IMPLEMENTATION.md](IMPLEMENTATION.md)** (architecture, schema,
diagrams) · **[RUNBOOK.md](RUNBOOK.md)** (setup, daily use, troubleshooting)

Interactive docs (a browser UI that runs any of these without curl):
**http://localhost:8000/docs**

---

## 1. Setup (once, on a fresh machine)

Full detail in [RUNBOOK.md](RUNBOOK.md); the short version:

```powershell
# 1. dependencies
python -m pip install -r requirements.txt

# 2. secrets - copy the template and fill in two values
Copy-Item .env.example .env
#    OPENROUTER_API_KEY=sk-or-v1-...      (from https://openrouter.ai/keys)
#    KRI_DB_PASS=...                       (your local MySQL root password)

# 3. build the whole database in one command: schema, load, working tables, verify
python main.py init-db

# 4. build the duplicate verdicts (uses the model, ~1 minute)
python main.py dedupe
```

**If MySQL already has `kri_system` loaded**, skip `init-db` and run
`python main.py setup` instead — that only adds the working tables and cannot lose data.

Expected after setup: `taxonomy 207 · risk 201 · indicator 80 · risk_indicator_map 251 ·
threshold_rule 327`.

### Start the server

```powershell
python -m uvicorn api:app --reload --port 8000
```

**One worker only — never `--workers 4`.** The `search_id` cache and the rate-limit counters
live in the process, so a review can land on a worker that never saw its own search. See
RUNBOOK.md §4a for the full reason.

### Authentication

Set `API_KEYS` in `.env` as comma-separated `key:principal` pairs:

```
API_KEYS=k-a1b2c3d4e5:a.khan,k-f6g7h8i9j0:z.athar
```

Then send the key on every call except `/api/health`:

```powershell
curl.exe -H "X-API-Key: k-a1b2c3d4e5" http://localhost:8000/api/indicators
```

Two things follow, and both are deliberate:

* **The principal is what gets recorded.** `reviewer` on `POST /api/reviews` and `chosen_by`
  on `POST /api/thresholds` are IGNORED when a key is presented — the audit trail carries
  the key's principal instead. A decision log whose signatures the caller chooses proves
  nothing about who approved anything.
* **The two model-backed routes are rate limited** per principal — `POST /api/search` (one
  model call) and `POST /api/duplicates/scan` (roughly a dozen). Exceeding it returns `429`
  with a `Retry-After` header. Default 30 per 60 seconds; see `API_MODEL_CALLS_PER_WINDOW`.

**With `API_KEYS` unset the API is OPEN** — useful for a localhost demo, and the commands
below then work without the header. Decisions are recorded as `anonymous`, or as
`"<name> (unverified)"` if the body supplies one. `GET /api/health` reports
`authentication: ok=false` while this is the case.

The examples below omit the header for brevity. Add `-H "X-API-Key: ..."` to every one of
them once `API_KEYS` is set, or set it once per session:

```powershell
$H = @{ "X-API-Key" = "k-a1b2c3d4e5"; "Content-Type" = "application/json" }
Invoke-RestMethod http://localhost:8000/api/indicators -Headers $H
```

Confirm before testing anything else — this is the one call that tells you what is wrong:

```powershell
curl.exe http://localhost:8000/api/health
```

`status` should be `ok`. `degraded` means a check failed but the API runs; each check
reports its own `detail`.

---

## 2. System

```powershell
# Health - every collaborator, never 500s
curl.exe http://localhost:8000/api/health

# Stage and task progress, read live from steps.json
curl.exe http://localhost:8000/api/status
curl.exe "http://localhost:8000/api/status?include_tasks=true"
```

## 3. The indicator library

```powershell
# All 80
curl.exe http://localhost:8000/api/indicators

# Filter by the AUTHORITATIVE type column (not the id)
curl.exe "http://localhost:8000/api/indicators?indicator_type=RAI"
curl.exe "http://localhost:8000/api/indicators?department=Identity"
curl.exe "http://localhost:8000/api/indicators?search=orphan"

# One indicator in full - ids are case-insensitive
curl.exe http://localhost:8000/api/indicators/IAM-KRI-001
curl.exe http://localhost:8000/api/indicators/iam-kri-001
```

## 4. Data quality

```powershell
# The 43 indicators whose id contradicts their type
curl.exe http://localhost:8000/api/data-quality/id-type-conflicts

# Duplicate verdicts already on file (free, no model calls)
curl.exe http://localhost:8000/api/duplicates

# Re-scan. adjudicate=false is free and writes to a SEPARATE file
curl.exe -X POST "http://localhost:8000/api/duplicates/scan?adjudicate=false"
curl.exe -X POST "http://localhost:8000/api/duplicates/scan?threshold=0.25"
```

## 5. Step 1 — search

```powershell
# Semantic match: finds "Third-party accounts past expiry" with NO shared keywords
curl.exe -X POST http://localhost:8000/api/search -H "Content-Type: application/json" -d "{\"risk\":\"vendors keep having access after their contract ends\",\"top_k\":5}"

# Honest abstention: no conduct indicators exist, so no_good_match = true
curl.exe -X POST http://localhost:8000/api/search -H "Content-Type: application/json" -d "{\"risk\":\"relationship managers may be mis-selling investment products to hit sales targets\"}"

# An existing Risk ID instead of free text
curl.exe -X POST http://localhost:8000/api/search -H "Content-Type: application/json" -d "{\"risk\":\"SEC-IAM-33\",\"top_k\":8}"

# Triggers a DUPLICATE overlap warning
curl.exe -X POST http://localhost:8000/api/search -H "Content-Type: application/json" -d "{\"risk\":\"we do not know which of our assets have been scanned for vulnerabilities\"}"
```

**Keep `search_id` from the response** — the next step needs it.

## 6. Step 2 — review

Paste the `search_id` you got above.

`reviewer` appears in the bodies below because these commands are written for an open
localhost server. **With `API_KEYS` set it is ignored** and the API key's principal is
recorded instead — send the header and you can drop the field entirely.

```powershell
curl.exe -X POST http://localhost:8000/api/reviews -H "Content-Type: application/json" -d "{\"search_id\":\"PASTE_SEARCH_ID\",\"reviewer\":\"A. Khan\",\"decisions\":[{\"indicator_id\":\"IAM-RAI-020\",\"decision\":\"accepted\",\"note\":\"direct match\"},{\"indicator_id\":\"IAM-KRI-001\",\"decision\":\"accepted\"},{\"indicator_id\":\"IAM-KRI-002\",\"decision\":\"rejected\",\"note\":\"covered elsewhere\"}]}"

# Every decision, including rejections
curl.exe http://localhost:8000/api/reviews/decisions
curl.exe "http://localhost:8000/api/reviews/decisions?limit=20"

# Accepted indicators queued for a threshold. has_threshold shows what still needs one
curl.exe http://localhost:8000/api/reviews/accepted
```

### The two guards worth demonstrating

```powershell
# Accepting a HELD-BACK candidate without a reason -> 422
curl.exe -X POST http://localhost:8000/api/reviews -H "Content-Type: application/json" -d "{\"search_id\":\"PASTE_SEARCH_ID\",\"reviewer\":\"A. Khan\",\"decisions\":[{\"indicator_id\":\"IAM-KRI-007\",\"decision\":\"accepted\"}]}"

# An indicator that was not in that shortlist -> 422 (no AI snapshot to record)
curl.exe -X POST http://localhost:8000/api/reviews -H "Content-Type: application/json" -d "{\"search_id\":\"PASTE_SEARCH_ID\",\"reviewer\":\"A. Khan\",\"decisions\":[{\"indicator_id\":\"SOC-KRI-006\",\"decision\":\"accepted\"}]}"
```

## 7. Step 3 — thresholds

```powershell
# BINDING: mandated by an SLA, so the model is never asked (ai_method is null)
curl.exe http://localhost:8000/api/thresholds/options/IAM-RAI-020

# ZERO TOLERANCE: one confirmed event is red, never averaged
curl.exe http://localhost:8000/api/thresholds/options/IAM-KRI-011

# STATISTICAL: the model names a method, then it is downgraded for lack of history
curl.exe http://localhost:8000/api/thresholds/options/SOC-KRI-001

# CAUGHT A REAL ERROR: green says 0 privileged orphans, amber tolerates 1
curl.exe http://localhost:8000/api/thresholds/options/IAM-KRI-002
```

As with `reviewer` above, `chosen_by` is ignored once `API_KEYS` is set — the key's principal
is what lands in `threshold_proposal.chosen_by`.

```powershell
# Choose the recommended option and set a recording frequency
curl.exe -X POST http://localhost:8000/api/thresholds -H "Content-Type: application/json" -d "{\"indicator_id\":\"IAM-RAI-020\",\"option_key\":\"1\",\"chosen_by\":\"A. Khan\",\"record_frequency\":\"weekly\"}"

# Hand-entered threshold - the only route with no history. reason is REQUIRED
curl.exe -X POST http://localhost:8000/api/thresholds -H "Content-Type: application/json" -d "{\"indicator_id\":\"SOC-KRI-001\",\"option_key\":\"1\",\"chosen_by\":\"A. Khan\",\"record_frequency\":\"monthly\",\"reason\":\"interim value from the SOC policy baseline\",\"manual\":{\"green_edge\":98,\"red_edge\":95}}"

# Thresholds chosen so far
curl.exe http://localhost:8000/api/thresholds
curl.exe "http://localhost:8000/api/thresholds?include_alternatives=true"
curl.exe "http://localhost:8000/api/thresholds?indicator_id=IAM-RAI-020"
```

### Prove the numbers are not the model's

```powershell
# Full arithmetic, no model call, nothing stored. Same input -> same output, always
curl.exe -X POST http://localhost:8000/api/thresholds/calculate -H "Content-Type: application/json" -d "{\"method_code\":\"mean_sd_12m\",\"values\":[12,15,9,22,11,14,18,10,13,16,12,19],\"direction\":\"lower_is_better\",\"unit\":\"count\"}"

# Refuses rather than computing from too little data -> 422
curl.exe -X POST http://localhost:8000/api/thresholds/calculate -H "Content-Type: application/json" -d "{\"method_code\":\"mean_sd_12m\",\"values\":[12,15,9]}"
```

## 8. Step 4 — record values and track

```powershell
# Record a value; it evaluates immediately
curl.exe -X POST http://localhost:8000/api/observations -H "Content-Type: application/json" -d "{\"indicator_id\":\"IAM-RAI-020\",\"value\":3,\"source\":\"IAM dashboard\"}"

# A specific period (re-posting the same period CORRECTS it, never duplicates)
curl.exe -X POST http://localhost:8000/api/observations -H "Content-Type: application/json" -d "{\"indicator_id\":\"SOC-KRI-006\",\"value\":6.4,\"period_end\":\"2026-07-08\",\"source\":\"SOC dashboard\"}"

# Recording against an indicator with no chosen threshold -> 409
curl.exe -X POST http://localhost:8000/api/observations -H "Content-Type: application/json" -d "{\"indicator_id\":\"VMPT-KRI-003\",\"value\":5}"

# A value its own UNIT makes impossible -> 422. A typo here would otherwise sit in the
# history for twelve periods pulling every mean and SD computed from it
curl.exe -X POST http://localhost:8000/api/observations -H "Content-Type: application/json" -d "{\"indicator_id\":\"IAM-KRI-007\",\"value\":250}"
curl.exe -X POST http://localhost:8000/api/observations -H "Content-Type: application/json" -d "{\"indicator_id\":\"IAM-RAI-020\",\"value\":-4}"

# History, with the band each value evaluated to
curl.exe http://localhost:8000/api/observations/SOC-KRI-006
curl.exe "http://localhost:8000/api/observations/SOC-KRI-006?limit=5"

# The tracking table, sorted worst-first
curl.exe http://localhost:8000/api/tracking
```

---

## 9. Prove the authentication and the rate limit

Start the server with keys set, then:

```powershell
$env:API_KEYS = "k-demo-alpha:a.khan,k-demo-beta:z.athar"
python -m uvicorn api:app --port 8000
```

```powershell
# No key -> 401 with a WWW-Authenticate header
curl.exe -i http://localhost:8000/api/indicators

# Wrong key -> 401. The key is never echoed back
curl.exe -i -H "X-API-Key: k-nope" http://localhost:8000/api/indicators

# Valid key -> 200
curl.exe -H "X-API-Key: k-demo-alpha" http://localhost:8000/api/indicators

# /api/health is the ONLY open route - a load-balancer probe has no key to present.
# It reports authentication.ok, so an open API is visible before it is exposed
curl.exe http://localhost:8000/api/health
```

**The forgery test.** Submit a `reviewer` the caller has no right to and confirm what is
actually recorded:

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

**The rate limit.** 31 duplicate scans in a minute against a limit of 30:

```powershell
1..31 | ForEach-Object {
  curl.exe -s -o NUL -w "$_ -> %{http_code}`n" -X POST `
    "http://localhost:8000/api/duplicates/scan?adjudicate=false" -H "X-API-Key: k-demo-alpha"
}
# calls 1-30 -> 200, call 31 -> 429

# The 429 carries Retry-After, so a client can back off correctly
curl.exe -s -D - -o NUL -X POST "http://localhost:8000/api/duplicates/scan?adjudicate=false" -H "X-API-Key: k-demo-alpha"

# Counted PER PRINCIPAL - the other key is unaffected
curl.exe -s -o NUL -w "%{http_code}`n" -X POST "http://localhost:8000/api/duplicates/scan?adjudicate=false" -H "X-API-Key: k-demo-beta"
```

---

## 10. Remote host

Swap the base URL, everything else is identical:

```powershell
curl.exe http://10.11.12.48:31530/api/health
curl.exe -X POST http://10.11.12.48:31530/api/search -H "Content-Type: application/json" -d "{\"risk\":\"vendors keep having access after their contract ends\"}"
```

Behind a reverse proxy on a sub-path, set `API_ROOT_PATH=/indicator-agent` so the OpenAPI
docs generate correct URLs.

---

## Reference

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | every collaborator's readiness |
| GET | `/api/status` | stage/task progress |
| GET | `/api/indicators` | list, with `indicator_type` / `department` / `search` |
| GET | `/api/indicators/{id}` | one indicator in full |
| GET | `/api/data-quality/id-type-conflicts` | the 43 id/type conflicts |
| GET | `/api/duplicates` | verdicts on file |
| POST | `/api/duplicates/scan` | re-scan (`adjudicate`, `threshold`) |
| POST | `/api/search` | rank the library against a risk |
| POST | `/api/reviews` | record accept / reject / defer |
| GET | `/api/reviews/decisions` | full audit trail |
| GET | `/api/reviews/accepted` | the threshold queue |
| GET | `/api/thresholds/options/{id}` | every option, with computed numbers |
| POST | `/api/thresholds` | choose one |
| GET | `/api/thresholds` | chosen (or all, with `include_alternatives`) |
| POST | `/api/thresholds/calculate` | deterministic calculator, stores nothing |
| POST | `/api/observations` | record a measured value |
| GET | `/api/observations/{id}` | recorded history |
| GET | `/api/tracking` | the tracking table |

### Status codes

| Code | Meaning |
|---|---|
| 200 / 201 | fine |
| 404 | unknown indicator, or an expired `search_id` |
| 409 | conflicts with current state (e.g. no chosen threshold) |
| 422 | invalid input, or a governance rule was broken (missing override reason) |
| 503 | the database or model provider is unreachable, or tables are missing |

Errors always return the same shape, and never leak internals:

```json
{"error": {"code": "validation_error", "message": "...", "details": {...},
           "request_id": "e8fe61c559ea"}}
```

`request_id` is echoed in the `x-request-id` header and appears in the server log — quote
it when reporting a problem. 5xx bodies carry a generic message only; the detail is logged
server-side.

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | — | **required** |
| `KRI_DB_PASS` | — | **required** |
| `OPENROUTER_MODEL` | `anthropic/claude-sonnet-4.5` | model |
| `INDICATOR_MIN_SCORE` | `70` | quality-bar floor |
| `INDICATOR_RELATIVE_DROP` | `20` | max points below the top candidate |
| `API_SEARCH_CACHE_TTL` | `3600` | seconds a `search_id` stays valid |
| `API_ENABLE_DOCS` | `true` | serve `/docs` and `/redoc` |
| `API_CORS_ORIGINS` | `*` | comma-separated origins |
| `API_ROOT_PATH` | — | sub-path when behind a proxy |

Full list in `.env.example`.

---

## Two limitations to know

**`search_id` is held in memory.** It does not survive a server restart and is not shared
across replicas, so a review must follow its search on the same process. That is deliberate:
the recorded decision has to carry the model's *actual* scores and wording, and the
alternative — trusting the client to post them back — would let a caller forge the audit
trail. `SearchResultStore` in `api/services/cache.py` is the interface to implement for
Redis when this runs multi-replica.

**Values are supplied, never fetched.** There is no connection to source systems, so
`POST /api/observations` is the only way history is created. Nothing in this project
fabricates a measurement.
