# Implementation Documentation

**AI Agent for Indicator Identification & Threshold Recommendation**
CIB Security & Technology Risk Management (STRM)

> **AI recommends. Rules calculate. Data proves. Humans approve.**

---

## Contents

1. [What it does](#1-what-it-does)
2. [Architecture](#2-architecture)
3. [The pipeline, end to end](#3-the-pipeline-end-to-end)
4. [Inputs and outputs](#4-inputs-and-outputs)
5. [Database schema](#5-database-schema)
6. [Stage 2 — search and the three guards](#6-stage-2--search-and-the-three-guards)
7. [Stage 3 — the human check](#7-stage-3--the-human-check)
8. [Stage 4 — the threshold engine](#8-stage-4--the-threshold-engine)
9. [Stage 6 — recording and tracking](#9-stage-6--recording-and-tracking)
10. [Design decisions and why](#10-design-decisions-and-why)
11. [File inventory](#11-file-inventory)
12. [Status and known gaps](#12-status-and-known-gaps)

Companion documents: **[API.md](API.md)** (18 endpoints + curl) · **[RUNBOOK.md](RUNBOOK.md)** (setup + daily use)

---

## 1. What it does

A risk manager describes a risk in plain English. The agent returns a ranked shortlist of
candidate indicators (KRI/KCI/RAI) from an existing 80-indicator library, a human accepts
or rejects each one, a threshold is derived and chosen, and measured values are then
recorded against it and evaluated green/amber/red.

**What the AI is allowed to do**

| The AI does | The AI never does |
|---|---|
| Rank existing indicators by relevance | Invent an indicator |
| Explain why each one fits | Produce a threshold number |
| Name a calculation *method* | Compute a threshold |
| Judge whether two indicators duplicate | Approve, activate or sign off anything |
| Say "nothing here fits" | Alter the indicator library |

Every indicator id the model returns is checked against the database and dropped if it does
not exist. Every fact shown to a human — name, type, threshold, owner — is re-read from the
database, never taken from the model's reply.

**Scale of the current library**

| | Count |
|---|---|
| Indicators (KRI 37 · KCI 37 · RAI 6) | 80 |
| Reference risks | 201 |
| Risk↔indicator links | 251 |
| Taxonomy rows | 207 |
| Parsed threshold conditions | 327 |
| Departments covered | 4 — IAM, Security Architecture, SOC, Vulnerability Management |

---

## 2. Architecture

Two interfaces over one core. The CLI and the REST API both call the same stage modules, so
they cannot drift apart.

```mermaid
flowchart TB
  subgraph ENTRY["ENTRY POINTS"]
    CLI["main.py / flow.py<br/>guided terminal session"]
    API["api/ (FastAPI)<br/>18 REST operations"]
  end

  subgraph CORE["core/ — shared plumbing, no stage owns it"]
    CFG["config.py<br/>typed settings from .env"]
    DB["db.py<br/>READ-ONLY (every statement a SELECT)"]
    LLM["llm.py<br/>the only provider call"]
    TS["textsim.py<br/>IDF similarity, no deps"]
  end

  subgraph STAGES["STAGE MODULES — the logic"]
    S0["stage0_data/<br/>Excel → MySQL"]
    S2["stage2_search/<br/>search · dq · dedupe"]
    S3["stage3_review/<br/>review · store"]
    S4["stage4_thresholds/<br/>binding · calculator<br/>recommend · validate<br/>options · choose"]
    S6["stage6_tracking/<br/>store · evaluate"]
  end

  MYSQL[("MySQL kri_system<br/>15 tables")]
  RPT["reports/<br/>Excel deliverables"]

  CLI --> STAGES
  API --> STAGES
  STAGES --> CORE
  CORE --> MYSQL
  S3 -.->|"WRITES review_*"| MYSQL
  S4 -.->|"WRITES threshold_*"| MYSQL
  S6 -.->|"WRITES observations"| MYSQL
  STAGES --> RPT
```

### The dependency rule

**Imports only ever point inward to `core`.** No stage imports another stage's plumbing, so
a new stage can be added without tangling the existing ones. The one cross-stage import is
Stage 3 → Stage 2's `search`, which is the correct direction: later depends on earlier.

### Write surface

Three modules write to the database, and only ever to their own stage's tables:

| Module | Writes | Never touches |
|---|---|---|
| `stage3_review/store.py` | `review_session`, `review_decision` | Stage 0 tables |
| `stage4_thresholds/store.py` | `threshold_proposal`, `threshold_proposal_condition` | Stage 0 / Stage 3 tables |
| `stage6_tracking/store.py` | `indicator_observation` | everything else |

`core/db.py` is read-only, and that is verifiable by reading one short file — every
statement in it is a `SELECT`. "The agent cannot alter the library" is a checkable claim,
not an assurance.

### API layer structure

```
api/
├── settings.py       one typed, fail-fast settings object (composes core.config)
├── schemas.py        Pydantic models at every input/output boundary
├── errors.py         domain exceptions → HTTP codes, non-leaky messages
├── dependencies.py   composition root: collaborators wired once at startup
├── services/         stateful services with injected providers
│   ├── base.py       BaseService / LlmBackedService, per-request connections
│   ├── cache.py      SearchResultStore strategy (in-memory implementation)
│   ├── catalogue.py  health · status · indicators · data quality · duplicates
│   ├── search.py     Stage 2
│   ├── review.py     Stage 3
│   ├── thresholds.py Stage 4
│   └── tracking.py   Stage 6
└── routers/          thin: validate → delegate → return a model
```

---

## 3. The pipeline, end to end

22 steps in execution order. Steps 1–5 are the model ranking; **6–11 are guards applied in
code after it replies** — the model is trusted for judgement, not for restraint; 12–16 are
the human check; 17–22 turn an accepted indicator into a threshold.

```mermaid
flowchart TD
  A["1. A risk arrives<br/>plain English, or a Risk ID"] --> B["2. Resolve it<br/>Risk ID → pull the risk + already-linked indicators"]
  B --> C["3. Read all 80 indicators<br/>core/db.py, read-only"]
  C --> D["4. Build the prompt<br/>risk + catalogue + 5 criteria<br/>+ scoring rubric + 'abstain if nothing fits'"]
  D --> E["5. The model ranks<br/>core/llm.py → strict JSON"]

  E --> F["6. GUARD: drop invented ids<br/>not in the DB → discarded"]
  F --> G["7. GUARD: re-read the facts<br/>name/type/threshold from the DB"]
  G --> H["8. GUARD: flag id/type conflicts<br/>43 of 80 affected"]
  H --> I["9. GUARD: the quality bar<br/>score ≥ 70 AND within 20 of top"]
  I --> J{"10. Anything left?"}
  J -->|"no"| K["ABSTAIN<br/>propose a new indicator"]
  J -->|"yes"| L["11. GUARD: duplicate/overlap warning"]

  L --> M["12. Two bands shown<br/>RECOMMENDED / HELD BACK"]
  M --> N["13. Full detail on request<br/>placeholders stamped UNCONFIRMED"]
  N --> O["14. Human decides each one<br/>accept / reject / defer"]
  O --> P["15. Saved with an AI snapshot<br/>score, band, rank, rationale"]
  P --> Q["16. Accepted → threshold queue"]

  Q --> R{"17. Is the number<br/>already mandated?"}
  R -->|"yes"| S["Adopt VERBATIM<br/>the model is never asked"]
  R -->|"no"| T{"18. Zero tolerance?"}
  T -->|"yes"| U["Red on the first event<br/>never averaged"]
  T -->|"no"| V["19. The model names a METHOD<br/>from a closed list. No numbers."]
  V --> W["20. The engine computes<br/>plain Python + a trace"]
  S --> X["21. VALIDATE<br/>8 checks, incl. dilution"]
  U --> X
  W --> X
  X --> Y["22. Human chooses an option<br/>+ sets a recording frequency"]
  Y --> Z["Record values → GREEN/AMBER/RED"]
```

### Plain-text pipeline

```
RISK IN ──> resolve ──> read 80 indicators ──> prompt ──> MODEL RANKS
                                                             │
   ═══════════════ GUARDS, in code, after the model ═════════╪══════════════
     drop invented ids → re-read facts from DB → flag id/type conflicts
     → quality bar (≥70 AND within 20 of top) → abstain if nothing clears
     → duplicate/overlap warning
   ═══════════════════════════════════════════════════════════╪══════════════
                                                             v
                                            TWO BANDS: recommended / held back
                                                             │
                                              HUMAN: accept / reject / defer
                                                             │
                                       saved + AI snapshot ──> threshold queue
                                                             │
   ══════════════ THRESHOLD ROUTES, in this order ═══════════╪══════════════
     1 binding?        → adopt the mandate verbatim, model never asked
     2 zero tolerance? → red on first event, never averaged
     3 otherwise       → model names a METHOD; engine computes the numbers
     4 manual entry    → always available; the only route with no history
   ═══════════════════════════════════════════════════════════╪══════════════
                                                             v
                                     VALIDATE (8 checks) ──> HUMAN CHOOSES
                                                             │
                                             + recording frequency
                                                             v
                              RECORD A VALUE ──> GREEN / AMBER / RED
```

---

## 4. Inputs and outputs

### Inputs

| Input | Format | Where it enters | Notes |
|---|---|---|---|
| Indicator library | Excel worksheet | `stage0_data/load_data.py` | 80 rows → `indicator` + child tables |
| Risk library | Excel worksheet | same | 201 rows → `risk` |
| Risk↔indicator map | Excel worksheet | same | 251 rows |
| Taxonomy | Excel worksheet | same | 207 rows |
| Threshold text | free text column | `stage0_data/threshold_parser.py` | → 327 structured conditions (295 high / 32 low confidence) |
| **A risk to assess** | plain English or a Risk ID | `flow.py` / `POST /api/search` | the primary runtime input |
| **A reviewer's decisions** | accept / reject / defer + notes | `flow.py` / `POST /api/reviews` | |
| **A threshold choice** | option key + frequency (+ reason) | `flow.py` / `POST /api/thresholds` | |
| **A measured value** | number + period end | `flow.py` / `POST /api/observations` | typed by a human; nothing is fetched |
| Configuration | `.env` | `core/config.py` | only reader of the environment |

### Outputs

| Output | Format | Produced by |
|---|---|---|
| Ranked shortlist, two bands | terminal / JSON | `stage2_search/search.py` |
| Abstention + what a new indicator must measure | terminal / JSON | same |
| ID/type conflict report | terminal + CSV | `stage2_search/dq.py` |
| Duplicate verdicts | terminal + CSV | `stage2_search/dedupe.py` |
| Review audit trail | MySQL + CSV | `stage3_review/store.py` |
| Threshold proposals with derivation traces | MySQL + CSV | `stage4_thresholds/store.py` |
| Tracking table with RAG status | terminal / JSON / CSV | `stage6_tracking/` |
| Implementation workbook | `.xlsx` | `reports/implementation_workbook.py` |
| Demonstration workbook | `.xlsx` | `reports/demo_workbook.py` |

### Generated files

| Path | Contents | Regenerate with |
|---|---|---|
| `exports/dq_indicator_type_conflicts.csv` | the 43 conflicts | `python main.py dq` |
| `exports/dq_indicator_duplicates.csv` | **read at runtime** by the overlap check | `python main.py dedupe` |
| `exports/dq_indicator_duplicate_nominees.csv` | wording-only nominations | `python main.py dedupe --no-llm` |
| `exports/stage3_review_decisions.csv` | full decision log | `python main.py log` |
| `exports/stage4_threshold_proposals.csv` | proposals + conditions | `python main.py thresholds --list` |
| `exports/stage6_tracking_table.csv` | the tracking table | `python main.py track` |

⚠️ `dq_indicator_duplicates.csv` is not merely a report — live searches read it to reuse
adjudicated verdicts. Losing it degrades overlap warnings to a weaker wording-only check
without any error.

---

## 5. Database schema

`kri_system`, MySQL 8. **15 tables in three groups.**

```mermaid
erDiagram
  indicator ||--o{ indicator_department : "has"
  indicator ||--o{ indicator_control : "maps to"
  indicator ||--o{ indicator_risk_theme : "tagged"
  indicator ||--o{ threshold_rule : "parsed conditions"
  indicator ||--o{ risk_indicator_map : "linked"
  risk ||--o{ risk_department : "has"
  risk ||--o{ risk_control : "maps to"
  risk ||--o{ risk_indicator_map : "linked"
  indicator ||--o{ review_decision : "ruled on"
  review_session ||--o{ review_decision : "contains"
  indicator ||--o{ threshold_proposal : "proposed for"
  threshold_proposal ||--o{ threshold_proposal_condition : "bands"
  indicator ||--o{ indicator_observation : "measured"
```

### Group A — the library (Stage 0). Written only by the loader.

**`indicator`** — 80 rows, 25 columns. The catalogue the agent searches.

| Column | Type | Notes |
|---|---|---|
| `indicator_id` | varchar(30) PK | e.g. `IAM-KRI-001`. **The middle segment is a serial namespace, NOT a type** |
| `name` | varchar(512) | |
| `indicator_type` | enum(KRI,KCI,RAI) | **authoritative** — disagrees with the id in 43 of 80 rows |
| `risk_theme_raw`, `example_risk_scenario` | text | |
| `definition`, `formula` | text | what it measures and how |
| `unit` | enum | Percentage · Count · Hours/days · Other |
| `frequency` | varchar(100) | often a *range* ("Monthly / Quarterly") |
| `data_source` + `data_source_confirmed` | varchar + bool | **all 80 unconfirmed** |
| `data_owner` + `data_owner_confirmed` | varchar + bool | **all 80 unconfirmed** |
| `threshold_basis` + `_confirmed` | enum + bool | SLA · Historical Average · Risk Appetite. **all 80 unconfirmed** |
| `threshold_raw` | text | kept verbatim, never overwritten |
| `evidence_requirement`, `trigger_action`, `escalation_route`, `report_to` | text | consequences of a breach |
| `status`, `validation_required`, `source_reference` | varchar | |

**`threshold_rule`** — 327 rows. One row per *condition*, not per indicator, because real
thresholds are compound and multi-unit.

| Column | Notes |
|---|---|
| `rule_id` PK, `indicator_id` FK | |
| `band` | green / amber / red |
| `condition_seq` | order within the band |
| `operator` | `=` `>` `>=` `<` `<=` `between` |
| `value_low`, `value_high` | numeric edges |
| `unit` | percent · count · hours · days |
| `join_to_next` | AND / OR — **`IAM-KRI-001`'s amber is "1 account **OR** ≤1% breach"** |
| `parse_confidence` | high (295) / low (32) |
| `raw_fragment` | the source text, preserved |
| `metric_label` | which population this condition counts |

**`risk`** — 201 rows, 18 columns · **`taxonomy`** — 207 rows · **`risk_indicator_map`** —
251 rows (`risk_exists=FALSE` marks the one known orphan, `TECH-TPR-02`) ·
**`indicator_department`** 133 · **`indicator_control`** 1,602 ·
**`indicator_risk_theme`** 143 · **`risk_department`** 253 · **`risk_control`** 3,408.

### Group B — the human check (Stage 3). `05_stage3_schema.sql`

**`review_session`** — one row per "a human reviewed a risk".

| Column | Notes |
|---|---|
| `session_id` PK | `RS-YYYYMMDD-NNN`, derived from stored rows |
| `created_at`, `reviewer` | |
| `risk_input` | verbatim as typed |
| `input_type` | existing_risk / free_text |
| `risk_id` | **deliberately no FK** — a brand-new risk may not be in the library, and one known orphan exists |
| `model`, `min_score`, `relative_drop` | the conditions the AI ran under |
| `candidates_shown`, `no_good_match`, `agent_note` | |
| `status` | completed / abandoned |

**`review_decision`** — one row per candidate ruled on.

| Column | Notes |
|---|---|
| `decision_id` PK, `session_id` FK (cascade), `indicator_id` FK | |
| `decision` | accepted / rejected / **deferred** (= "request more evidence") |
| `reviewer_note`, `decided_at` | |
| `band`, `rank_shown`, `ai_score`, `ai_rationale`, `early_warning`, `already_linked`, `id_type_conflict` | **an AI snapshot**, duplicated on purpose |

> The snapshot is duplicated because the model is not deterministic. Re-running the search
> would not reproduce those values, and an audit trail that cannot reproduce its own
> evidence is worthless. Rejections are kept too — they are the more useful half.

### Group C — thresholds and tracking (Stages 4 & 6). `06_stage4_schema.sql`

**`threshold_proposal`** — 27 columns. A proposal, never an active threshold.

| Column | Notes |
|---|---|
| `proposal_id` PK | `TP-YYYYMMDD-NNN` |
| `indicator_id` FK, `risk_id`, `source_session_id` | |
| **`route`** | `binding` · `zero_tolerance` · `statistical` · `blocked` — **the governance-critical column** |
| `binding_source` | regulation · board_appetite · policy · contract_sla · existing_approved |
| `method_code`, **`method_source`** | `rule` when the binding/zero-tolerance checks decided before the AI was asked |
| `ai_rationale` | the model's reasoning, digits masked |
| `direction` | lower_is_better / higher_is_better |
| `data_points_used`, `data_window` | statistical route only |
| **`calc_trace`** | the arithmetic in words, so a human can re-derive it by hand |
| `zero_tolerance`, `zero_tolerance_evidence` | |
| `validation_status`, `validation_notes` | passed / warnings / failed |
| `status`, `blocked_reason` | proposed / blocked / withdrawn |
| `chosen`, `chosen_at`, `chosen_by`, `chosen_reason` | exactly one current per indicator |
| `record_frequency`, `next_due` | the recording schedule |

**`threshold_proposal_condition`** — mirrors `threshold_rule`'s shape. Flattening a compound
threshold to a single green/amber/red triple would silently delete privileged carve-outs —
the "accidental dilution" that Stage 4 exists to prevent. Adds
`carried_from_rule_id` (provenance), `qualitative_note`, `needs_human`.

**`indicator_observation`** — measured history.

| Column | Notes |
|---|---|
| `observation_id` PK, `indicator_id` FK | |
| `period_end` | **UNIQUE with indicator_id** — re-posting a period *corrects* it |
| `value`, `unit`, `source`, `loaded_at` | |
| `is_estimate` | stored but **excluded from statistical baselines** |

> This table starts **empty and stays empty until a human records a value.** Nothing in the
> project fabricates a measurement — a made-up history would produce a real-looking
> threshold with no basis, which is the worst failure this system could have.

### ⚠️ A schema hazard worth knowing

`01_schema.sql` sets `FOREIGN_KEY_CHECKS = 0` and drops `indicator`, which
`review_decision` and `threshold_proposal` reference. Rebuilding the library would drop the
parent table out from under recorded decisions. It therefore requires
`python main.py setup --rebuild-library` plus a typed confirmation, and plain `setup` never
touches it.

---

## 6. Stage 2 — search and the three guards

### The ranking

The whole 80-indicator catalogue goes into the prompt with the risk, five ranking criteria
(relevance, early-warning value, actionability, data availability, duplication risk) and an
explicit scoring rubric. The model returns strict JSON.

**Verified semantic behaviour:** *"vendors keep having access after their contract ends"*
finds `IAM-RAI-020` *"Third-party accounts past expiry"* — **no shared keywords.** Keyword
search cannot do this.

### Guard 1 — indicator type authority

An id like `IAM-RAI-020` looks like it declares a type. It does not.

| | Count |
|---|---|
| Indicators whose id segment contradicts `indicator_type` | **43 of 80** |
| KCIs carrying `-KRI-` | 31 |
| KCIs carrying `-RAI-` | 6 |
| RAIs carrying `-KRI-` | 6 |
| `-RAI-` ids that are actually RAI | **0** |

The rule: **the `indicator_type` column is authoritative.** The ranker always read the
column, so results were never affected — but a reader comparing the two sees a
contradiction, so every affected candidate is flagged `!`.

**No ids were renamed.** They are referenced by `risk_indicator_map` (251 rows),
`indicator_control`, `threshold_rule` and circulated documents; renaming is a planned
cascading change and the report is its input.

### Guard 2 — the quality bar

The model pads. Asked for five candidates it returns five: it once offered
*"Firewall rules lacking owner or recertification"* scored **72** for a staff-mover access
risk, beside a genuine 95. Instructing it not to pad does not work, so the bar is enforced
in code after the reply.

| Test | Default | Why it is needed |
|---|---|---|
| Absolute floor | score ≥ **70** | a weak match is not a recommendation |
| Relative drop | within **20** of the top score | scores bunch high — 72 would have passed a floor of 70, but sat 23 below the top |

**Both must pass.** Failures are banded HELD BACK with the reason printed. If nothing clears
the bar the agent **abstains** and states what a new indicator would need to measure.
Abstention has two triggers, both tested: model-initiated, and bar-initiated.

### Guard 3 — duplicate detection

Two stages, because neither extreme works alone.

```
3,160 pairs  ──[ IDF-weighted wording similarity, free ]──>  16 nominated
                                                                  │
                                              [ the model judges only these ]
                                                                  v
                             2 DUPLICATE · 3 OVERLAPPING · 11 DISTINCT
```

Wording alone pairs unrelated indicators (*"orphan accounts without owner"* vs
*"vulnerabilities without remediation owner"*). Sending all 3,160 to a model is slow and
expensive. Confirmed duplicates in this library:

| Pair | Why |
|---|---|
| `VMPT-KRI-003` ↔ `VMPT-KRI-005` | same measurement, inverted (covered vs not scanned) |
| `IAM-KRI-007` ↔ `IAM-RAI-017` | same process, as a shortfall vs as a rate |

Similarity is an **IDF-weighted score, not a percentage** — the library median pair scores
0.05 and the highest 0.38, so 0.25 is high. Live searches reuse stored verdicts: a confirmed
duplicate warns however its wording scores, and a confirmed-DISTINCT pair never warns.

---

## 7. Stage 3 — the human check

Nothing reaches Stage 4 unless a human accepted that indicator for that risk. The accepted
list *is* the threshold queue.

**What the reviewer is shown** (`d <n>`), in four groups:

1. **What it measures** — definition, formula, unit, frequency, example scenario
2. **Can we measure it** — data source / owner / threshold basis, each stamped
   **`** UNCONFIRMED - AI-suggested placeholder **`**, because all 80 are unconfirmed and a
   reviewer shown an owner name without that warning would assume it was agreed
3. **The threshold as it stands** — raw text, how many conditions parsed, how many at low
   confidence, labelled as Stage 4's job
4. **Consequences** — evidence required, action on breach, escalation route, and which
   other risks already use it

**Three decisions:** accepted · rejected · deferred (= request more evidence). Accepting a
HELD-BACK candidate is an override and **requires a written reason**.

---

## 8. Stage 4 — the threshold engine

The governance separation, applied hard: **the AI names a method, a deterministic engine
computes the numbers, a human chooses.**

### Four routes, tried in this order. The order is the control.

```mermaid
flowchart LR
  A["accepted<br/>indicator"] --> B{"1. already<br/>mandated?"}
  B -->|"SLA · regulation<br/>Board appetite"| C["ADOPT VERBATIM<br/>model never asked<br/>35 of 80"]
  B -->|no| D{"2. zero<br/>tolerance?"}
  D -->|"fraud · breach<br/>privileged"| E["RED on first event<br/>never averaged<br/>30 of 80"]
  D -->|no| F["3. model names<br/>a METHOD<br/>15 of 80"]
  F --> G["4. engine computes<br/>+ a trace"]
  C --> H["VALIDATE<br/>8 checks"]
  E --> H
  G --> H
  H --> I["human chooses<br/>+ frequency"]
```

Asking the model first and checking mandates afterwards would mean it had already suggested
an approach for a figure the bank cannot change — and whoever read that suggestion would be
anchored by it.

### Route distribution across the library

| Route | Indicators | Is the model consulted? |
|---|---|---|
| Binding (mandate adopted verbatim) | **35** | No |
| Zero tolerance | **30** | No |
| Statistical | **15** | Yes — for a method only |

So the model is asked about thresholds for **15 of 80** indicators, and produces a number
for **none**.

### The closed method catalogue

Task 4.4 is only enforceable because the list is fixed in code.

| Code | Bands | Needs | AI may pick |
|---|---|---|---|
| `adopt_binding_rule` | copied verbatim | 0 | no — rule only |
| `zero_tolerance` | green 0, red ≥ 1, no amber | 0 | no — rule only |
| `mean_3m` | amber at the mean, red at 2× (or ½ when higher is better) | 3 | yes |
| `mean_sd_12m` | amber mean+1SD, red mean+2SD | 12 | yes |
| `percentile_12m` | amber p75, red p90 — for spiky history | 12 | yes |
| `best_observed` | hold a demonstrated best, median = failure | 6 | yes |
| `manual_entry` | the reviewer types both edges | 0 | always offered |

### How the model is constrained to a method

1. It must return a `method_code` from the closed catalogue — anything else is rejected
2. The response schema **has no field for a value**
3. Digits in its prose are masked (`aim for under 5%` → `under #%`) with a visible notice —
   period counts like "needs 12 periods" are allowed through, since counting is not proposing
4. A method whose data requirement cannot be met is **downgraded**, and the substitution is
   recorded

**Verified live** on `SOC-KRI-006`: the model chose `mean_sd_12m` → the engine downgraded to
`mean_3m` (0 periods exist) → the sanitiser masked a number → the proposal was **blocked**
for want of data. Four guards firing in sequence.

### The calculator shows its working

```
12-period mean + standard deviation.
  observations (12): [12.0, 15.0, 9.0, 22.0, 11.0, 14.0, 18.0, 10.0, 13.0, 16.0, 12.0, 19.0]
  mean = 14.25   sample SD = 3.91
  green edge = mean + 1 SD = 18.16
  red edge   = mean + 2 SD = 22.07
  direction = lower_is_better, so bands run ascending
```

A threshold nobody can re-derive cannot be defended to a committee or an auditor, and *"the
model said so"* is not a derivation. Too few observations → **refuse**, never estimate.

### Validation — 8 checks (task 4.5)

| # | Check | Severity |
|---|---|---|
| 1 | bands present at all | FAIL |
| 2 | **zero-tolerance dilution** | FAIL / WARN |
| 3 | band ordering and overlap, **compared per unit** | FAIL |
| 4 | percentages within 0–100 | FAIL |
| 5 | unit consistency with the indicator | WARN |
| 6 | data adequacy (computed thresholds only) | FAIL / WARN |
| 7 | conditions a machine cannot evaluate | WARN |
| 8 | unconfirmed mandate | WARN |

**The dilution check is the important one**, and it is both *scope*- and *authority*-aware:

- **Scope.** Zero tolerance applies to *subjects*, not whole indicators. `IAM-RAI-020` reads
  *"green: 0 **privileged** accounts | amber: 1 **non-privileged** account ≤ 5 days"* — zero
  tolerance for privileged **plus** a deliberately tolerated tier for everything else. A
  boolean-only detector rejected that correct threshold, so the detector returns a scope and
  reads `non-privileged` as a carve-out.
- **Authority.** **You cannot dilute a threshold you adopted verbatim.** On the binding
  route the numbers came from a regulation or an SLA, so a graduated band is reported for
  confirmation, not failed. Dilution is a FAIL only where this engine built the bands.

A FAIL is recorded as `blocked` **with its reason** — never as a proposal, and never
silently dropped, so the same indicator is not retried and re-blocked with no trail.

**It caught a real error in the source data:** `IAM-KRI-002`'s green says *0 critical or
privileged orphan accounts* while its amber tolerates *1*. A genuine contradiction a human
review missed.

### Direction comes from the bands, not the name

`IAM-KRI-007` is called *"Access reviews overdue or incomplete"* — which reads as
lower-is-better — but its threshold is written as completion percentages (green 100%, red
<95%) where **higher** is better. The name describes the problem; the bands describe the
measurement, and the bands win. Getting this backwards produces a threshold that turns
green precisely when the control is failing.

---

## 9. Stage 6 — recording and tracking

### Recording

A human types the measured value. There is **no connection to source systems**, so this is
the only way `indicator_observation` is populated. Restricted to indicators with a **chosen
threshold** — a value with nothing to compare it against is not worth capturing. Keyed on
`(indicator_id, period_end)`, so re-posting a period **corrects** it rather than adding a
duplicate that would distort every later baseline.

### Evaluation

Deterministic, no AI. **Worst matching band wins**, so a value satisfying both amber and red
reports RED. Explicit about what it cannot decide:

- only conditions matching the recorded unit are evaluated
- a value matching no band returns `UNKNOWN` with *"the threshold has a gap"*
- a condition carrying **both** a numeric rule and a qualitative rider has its numeric part
  evaluated, with the rider reported as still needing a human check

> That last point was a bug worth recording. Conditions flagged `needs_human` were being
> skipped entirely, so `IAM-RAI-020` with value **3** against a red band of `> 1 count`
> returned `UNKNOWN` — a real breach presented as unclassifiable, because half a readable
> rule was discarded with the rider. Now it correctly reports **RED**.

### The chicken-and-egg, and the way out

Statistical methods need history; history needs a threshold to record against. **Manual
entry** breaks the loop: type a starting threshold from policy or judgement, begin
recording, and the tracking table then tells you when a statistical re-base is possible:

```
SOC-KRI-006     4 recorded   enough history to re-base on a 3-period mean now
```

Re-basing **supersedes** the old threshold; the old row stays on the record marked
superseded, because exactly one threshold may be current per indicator.

---

## 10. Design decisions and why

| Decision | Reason |
|---|---|
| Guards run **after** the model replies, in code | The model is good at *which indicator fits* and unreliable at *restraint*. Judgement is left to it; restraint is enforced |
| Mandate and zero-tolerance checks run **before** the model | Asking for an approach to a figure the bank cannot change invites it to "improve" a mandate, and anchors the reader |
| The model may return a **method code only** | Enforced by a closed catalogue, a schema with no value field, and digit masking |
| Every computed threshold carries its **arithmetic** | A threshold nobody can re-derive cannot be defended. "The model said so" is not a derivation |
| Conditions stored **one row each** | Real thresholds are compound and multi-unit. Flattening deletes privileged carve-outs |
| Decisions store an **AI snapshot** | The model is not deterministic; an audit trail must carry its own evidence |
| Rejections are **kept** | They are where the model was confident and a human disagreed — the most useful feedback |
| `indicator_observation` starts **empty** | A fabricated history produces a real-looking threshold with no basis |
| Ids were **not renamed** despite 43 conflicts | 251 links plus circulated documents reference them; renaming is a planned cascading change |
| No embeddings / vector store | The router has no embeddings endpoint and 80 indicators do not need one. **Becomes a prerequisite** before the library reaches hundreds |
| Search results cached server-side for the API | The recorded decision must carry the model's *actual* scores; trusting the client to post them back would let a caller forge the audit trail |
| Imports point **inward to `core`** only | A new stage cannot tangle the existing ones |

---

## 11. File inventory

| Path | Purpose |
|---|---|
| `main.py` | the single CLI entry point; routes to every stage |
| `flow.py` | the guided session — state summary, suggested next step, chained steps |
| **`core/`** | |
| `config.py` | one typed settings object; the only reader of `.env` |
| `db.py` | all database **reads**. Every statement a `SELECT` |
| `llm.py` | the only provider call; rescues JSON from prose or fences |
| `textsim.py` | IDF-weighted similarity, stdlib only |
| **`stage0_data/`** | |
| `01_schema.sql` | the 10 library tables. **Destructive** — drops and recreates |
| `load_data.py` | Excel → MySQL, parsing thresholds on the way in |
| `threshold_parser.py` | threshold text → 327 structured conditions |
| `verify.py` / `export_data.py` / `run_sql.py` | post-load checks · CSV dump · SQL runner |
| **`stage2_search/`** | |
| `search.py` | **the core** — prompt, rank, drop invented ids, re-read facts, apply the bar |
| `dq.py` | the type-authority rule and the 43-conflict report |
| `dedupe.py` | two-stage duplicate detection + live overlap warnings |
| `cli.py` | quick look; records nothing |
| **`stage3_review/`** | |
| `05_stage3_schema.sql` | the 2 review tables. Additive, idempotent |
| `review.py` | the interactive session |
| `store.py` | **a writer** — sessions, decisions, the forward queue |
| **`stage4_thresholds/`** | |
| `06_stage4_schema.sql` | 3 tables. Additive, idempotent |
| `methods.py` | the **closed** method catalogue |
| `binding.py` | tasks 4.1 + 4.2 — mandates and zero tolerance. **No AI** |
| `recommend.py` | task 4.4 — the **only** file here that calls the model |
| `calculator.py` | task 4.3 — the arithmetic, with traces. **No AI** |
| `validate.py` | task 4.5 — 8 checks |
| `options.py` / `choose.py` | build the option set · the interactive choice + frequency |
| `engine.py` / `store.py` / `migrate.py` / `cli.py` | orchestration · **a writer** · schema top-ups · surface |
| **`stage6_tracking/`** | |
| `store.py` | **a writer** — observations only |
| `evaluate.py` | band selection. Deterministic, no AI |
| `cli.py` | record + the tracking table |
| **`api/`** | see [§2](#2-architecture) and [API.md](API.md) |
| **`reports/`** | `demo_workbook.py` (uses AI) · `implementation_workbook.py` (free) |
| `steps.json` | the project tracker — authoritative task status |
| `Data/` | the source spreadsheet |
| `.env.example` | committable template with every knob documented |

---

## 12. Status and known gaps

`python main.py status -v` prints this live from `steps.json`.

| Stage | Status | Position |
|---|---|---|
| 0 — Data Foundation | ✅ **done** | 15 tables, all counts verified |
| 1 — Expand Coverage | ⏳ 2/8 | **data work.** Owners unconfirmed; 0 conduct / op-loss / resilience indicators |
| 2 — Search Tool | 🔄 10/12 | **working.** Precision measurement outstanding |
| 3 — Human Check | ✅ **done** | accept/reject/defer with a full audit trail |
| 4 — Threshold Engine | 🔄 7/8 | **working.** Awaiting real history for the statistical route |
| 5 — Sign-off | ⏳ 0/4 | **not started.** Nothing is active |
| 6 — Live Tracking | 🔄 1.5/4 | manual recording + RAG evaluation ✅; auto-feeds and alerts ✗ |
| 7 / 8 — Testing, Pilot | ⏳ 0/8 | process stages — need real users |
| 9 — Packaging & Handover | 🔄 4/5 | API + docs ✅; automated tests outstanding |

### The gaps, plainly

1. ~~**No sign-off (Stage 5).**~~ **BUILT.** Five non-skippable gates (`chosen`,
   `validation`, `record`, `classification`, `approver`); approvals are effective-dated and
   versioned; superseded versions are retained, never overwritten; one-in-force per
   indicator is enforced by a generated column plus a UNIQUE index rather than by
   application code alone. Self-approval is permitted in a pilot but requires a written
   reason and is recorded as one.
2. ~~**No automated tests.**~~ **BUILT.** 371 offline assertions (`python main.py test` -
   no database, no model, no network) plus a 126-check campaign against the real deployment
   (`python main.py campaign`), which cleans up its own artefacts afterwards so test data
   never appears in the governance register.
3. **No automatic data feeds.** Values are typed by a human.
4. ~~**No breach alerts.**~~ **BUILT.** A Red - or three consecutive ambers - raises a
   durable `breach_event` naming the breach action, escalation route and accountable owner,
   which cannot be closed while a required 5x5 reassessment is outstanding. Notification is
   a pluggable transport: the default writes to `exports/breach_notifications/` and records
   **QUEUED, not sent**; `NOTIFY_TRANSPORT=smtp` delivers by email and records the server's
   response; a failure is recorded and retried rather than raised. Nothing is ever recorded
   as delivered unless a transport accepted it. *Still open:* posting to Teams/Slack, and
   parsing the prose escalation route into mailboxes (it is carried in the message body
   instead).
5. **No way to create a new indicator.** Stage 2 can say *"you need one"* but nothing can add
   it. **The weakest link in the loop.**
6. **Coverage is technology-only.** 0 conduct, 0 operational-loss, ~0 resilience indicators,
   so cross-domain ranking cannot be tested — only abstention can.
7. **Precision is unmeasured.** The 251 existing links **cannot** supply it: median 1 link
   per risk, so a correct 5-candidate shortlist would score 20% and the agent would be
   punished for being more thorough than the original manual mapping. They *can* support
   hit-rate/recall. Precision needs SME labels.
8. **The whole catalogue goes into every prompt.** Fine at 80; at several hundred it will
   degrade ranking and inflate cost.
9. **`search_id` is in-memory.** Does not survive a restart or work across replicas.

### Three asks that need people, not code

- **Business owners** to confirm data owners and sources for the 80 indicators — blocks go-live
- **An SME** to tick relevant / not-relevant on ~20 shortlists, so precision can be measured
- **A decision** on whether to load conduct / operational-loss / resilience indicators, or
  scope the pilot to technology risk only
