# AI Agent — Indicator Identification & Threshold Recommendation

An assistant for a bank's Security & Technology Risk Management (STRM) team. Describe a
risk in plain English and it returns a ranked shortlist of candidate indicators
(KRI/KCI/RAI) from an existing library — then a human accepts or rejects each one, on the
record.

> **AI recommends. Rules calculate. Data proves. Humans approve.**

The AI ranks from a fixed catalogue. It cannot invent an indicator, set a threshold, or
activate anything. Every id it returns is checked against the database and dropped if it
does not exist, and the name, type and threshold shown to a reviewer are re-read from the
database rather than taken from the model's reply.

---

## Quick start

```bash
python -m pip install -r requirements.txt
cp .env.example .env          # then fill in OPENROUTER_API_KEY and KRI_DB_PASS
python main.py setup          # creates the Stage 3 review tables (safe, additive)
python main.py test           # 371 assertions — offline, no database, no AI
python main.py doctor         # confirms everything is wired up
python main.py                # the guided session — start here
```

**REST API:** `python -m uvicorn api:app --reload --port 8000` → docs at
[localhost:8000/docs](http://localhost:8000/docs). See [`Docs/API.md`](Docs/API.md).

Requires MySQL 8 with the `kri_system` database loaded (see [Loading the
library](#loading-the-library)).

## One entry point

```bash
python main.py                        # interactive menu; you can also just type a risk
```

| Command | What it does |
|---|---|
| `python main.py review` | **the main flow** — shortlist, then you decide. **Records decisions** |
| `python main.py search "<risk>"` | quick look — prints a shortlist and stops. Records nothing |
| `python main.py thresholds` | **Stage 4** — see threshold options, choose one, set a recording frequency |
| `python main.py thresholds --explain` | how the four derivation routes are chosen |
| `python main.py record` / `track` | enter a measured value / the tracking table |
| `python main.py signoff` | **Stage 5** — approve a chosen threshold: five gates, effective-dated and versioned |
| `python main.py signoff --gaps` | what each waiting threshold still needs, and **who can supply it** |
| `python main.py signoff --explain` | the five gates and why each exists |
| `python main.py breaches` | the breach register — every Red, who must act, and whether they were told |
| `python main.py breaches --notify` | deliver the outstanding notifications (`--dry-run` to see them first) |
| `python main.py doctor` | health check. Run this first if anything misbehaves |
| `python main.py init-db` | **first run** — build the whole database from the source workbook |
| `python main.py setup` | create/repair the review + threshold tables (additive — cannot lose a decision) |
| `python main.py forward` | accepted indicators, queued for Stage 4 |
| `python main.py log` | every decision, including rejections |
| `python main.py dq` | indicators whose id contradicts their type |
| `python main.py dedupe` | near-duplicate scan (uses AI, ~1 min) |
| `python main.py demo` | demonstration workbook (uses AI, a few minutes) |
| `python main.py overview` | implementation workbook, 10 sheets (free) |
| `python main.py pdfs` | render the documentation as PDFs (free) |
| `python main.py status` | stage/task status from `steps.json` (`-v` for tasks) |

Flags pass through: `python main.py review --reviewer "A. Khan" --top 5`.

## Layout

```
main.py            the only entry point
core/              shared plumbing: config, db (READ-ONLY), llm, textsim
stage0_data/       Excel -> MySQL: schema, loader, threshold parser, verify, export
stage2_search/     ranking + the three guards: search, dq, dedupe, cli
stage3_review/     the human check: review, store (a writer), schema
stage4_thresholds/ the threshold engine: binding, calculator, recommend, validate, engine
stage5_signoff/    the approval gates: signoff, store, schema
stage6_tracking/   record values, the register, notification: store, evaluate,
                   breach, notify
reports/           Excel deliverables: implementation_workbook, demo_workbook
tests/             the automated suite — pure functions only, no DB, no AI
Data/              the source spreadsheet the loader reads
Docs/              IMPLEMENTATION.md · API.md · RUNBOOK.md · CODE_REVIEW_RESPONSE.md
exports/           generated CSVs (one is read at runtime — see below)
steps.json         the project tracker — authoritative task status
```

Imports only ever point **inward to `core`**. No stage imports another stage's plumbing,
so a new stage can be added without tangling the existing ones. Stage 3 does import
Stage 2's `search`, which is the correct direction — later depends on earlier.

`.env`, `exports/` and `steps.json` sit beside the packages on purpose: every path
resolves as `<package>/../<name>`, so the whole folder moves as one unit.

Individual modules still run directly: `python -m stage2_search.dedupe`,
`python -m stage0_data.verify`.

## How it works

The AI ranks; guards then run **in code, after the model replies** — the model is trusted
for judgement, not for restraint.

| Guard | What it stops |
|---|---|
| **Type authority** | An id like `IAM-RAI-020` looks like it declares a type. It does not — the middle segment is a serial namespace, and it contradicts the real type in **43 of 80** indicators. The `indicator_type` column is authoritative; conflicts are flagged `!` |
| **Quality bar** | Padding. Asked for 5 candidates the model returns 5 regardless — it once offered a firewall indicator scored 72 for a staff-mover access risk. A candidate is recommended only if it scores ≥70 **and** sits within 20 points of the top. Others are banded WEAK with the reason shown |
| **Duplicate detection** | Approving two indicators that measure the same thing in different words. 3,160 pairs are scored locally, then only the top ~16 go to the AI to judge — cheap filter, expensive judge |

If nothing clears the bar the agent **abstains** and says a new indicator is needed. That
path is exercised by a permanent out-of-coverage example in the demo workbook, so it
cannot silently rot.

## Stage 4 — how a threshold is derived

Same principle, applied harder: **the AI recommends the method, a deterministic engine
computes the numbers.** Four routes, tried in this order — and the order is the control.

| # | Route | What happens |
|---|---|---|
| 1 | **Binding** | Is the figure already dictated by regulation, Board appetite, policy or an SLA? Then the parsed conditions are adopted **verbatim** and the AI is never asked. Asking a model to suggest an approach for a figure the bank cannot move would invite it to "improve" a mandate |
| 2 | **Zero tolerance** | Confirmed fraud, data breach or regulatory breach is **Red on the first event, never averaged.** Scoped to subjects, so "0 privileged accounts / 1 non-privileged" is a legitimate partition rather than a violation |
| 3 | **AI picks the method** | Only if neither above applies. One code from a closed catalogue, no numbers — the response schema has no field for a value and digits in its prose are masked |
| 4 | **Engine computes** | Plain Python. Every method emits a trace of the arithmetic so a human can re-derive it by hand. Too few observations → refuse, never estimate |

Then validation (overlapping or reversed bands, percentages outside 0–100, thin data, and
**zero-tolerance dilution**). A failure is recorded as `blocked` with its reason, never as
a proposal.

`python main.py thresholds --explain` prints this. `--demo-calc "12,15,9,…"` proves the
arithmetic on a series you supply.

**Observations are entered by hand, and there are 14 of them across 6 indicators.** The
statistical route works — `SOC-KRI-006` is in force on a mean computed from real recorded
values — but it refuses for any indicator without enough history rather than estimating one.
Nothing here invents a history, because a fabricated one would produce a real-looking
threshold with no basis. Automated data feeds are the remaining Stage 6 work.

## Stage 5 — what sign-off guarantees

Approving a threshold turns a proposal into **the rule**: effective-dated, versioned, with a
named approver. Five gates, and none can be skipped by a flag.

| Gate | Refuses |
|---|---|
| `chosen` | Approving something no reviewer selected — that would make sign-off the *first* human act in the chain rather than the last |
| `validation` | A threshold the validator rejected. Approving it would put the bank's name to a figure the system itself refuses |
| `record` | An incomplete NG-03 minimum record. A rule whose breach action, escalation route, residual-risk consequence and provenance are unrecorded cannot be challenged, tested or audited |
| `classification` | An unresolved zero-tolerance candidate. Approving it settles by accident whether its amber band is a legitimate tier or is dilution |
| `approver` | An unnamed approver, or a **self-approval with no written reason**. One person may set and approve in a pilot, but never silently |

An approval **supersedes** rather than replaces: the old row keeps its `effective_from` and
gains an `effective_to`. That is what lets anyone ask *"which threshold was in force on this
date, and who approved it?"* and get an answer — the whole reason for having the stage.

`python main.py signoff --gaps` separates the fields the system can derive for itself from
the ones only a risk owner can answer, because a refusal that lumps them together makes an
ordinary data gap look like a defect. Two fields are owner decisions and are never defaulted:
the **residual-risk consequence** and the **second-line reviewer**. Neither exists anywhere
in the source library, and inventing either would put fabricated governance content behind a
named approval.

## Stage 6 — a breach becomes an event, and someone is told

A single Red — **or** three consecutive ambers escalating to Red — raises a durable
`breach_event` carrying the threshold's own breach action, escalation route and accountable
owner. It stays open until a named person acknowledges it, and it **cannot be closed** while
a required 5×5 impact-and-likelihood reassessment is outstanding.

Delivery is a pluggable transport, because the last hop depends on the bank's own mail
infrastructure:

| `NOTIFY_TRANSPORT` | Records | Behaviour |
|---|---|---|
| `outbox` *(default)* | `QUEUED` | Writes to `exports/breach_notifications/`. **Deliberately not "sent"** — an operator or scheduled job posts them on |
| `smtp` | `SENT` / `FAILED` | Emails via `SMTP_HOST` to `NOTIFY_TO`. A failure is recorded and retried next run, never raised |
| `none` | `SKIPPED` | For a machine that must not send |

**The rule this obeys: nothing is recorded as delivered unless a transport accepted it.** An
alerting feature that logs success while sending nothing is worse than having none, because
everybody then assumes somebody was told. Every outcome is written to the breach row, so
*"was anyone actually notified about this?"* has an answer instead of an assumption.

The escalation route is prose — *"IAM Forum; STRM dashboard; Red breaches to STRM and
applicable risk committee"* — so it is carried in the message **body** where a person reads
it, and delivery goes to the configured list. A breach owner recorded as an email address is
added; one recorded as a job title is not guessed at.

```bash
python main.py breaches --scan              # re-derive the register from recorded values
python main.py breaches --notify --dry-run   # who would be told, sending nothing
python main.py breaches --notify             # attempt delivery, record the outcome
```

## Stages

| Stage | Status | What it does |
|---|---|---|
| 0 — Data Foundation | ✅ done | 4 Excel sheets → 10 MySQL tables: 80 indicators, 201 risks, 251 links, 327 threshold rules |
| 1 — Expand Coverage | ⏳ pending | Confirm placeholder owners/sources, and load indicators for compliance, operational loss, resilience, conduct — **none exist today** |
| 2 — Search Tool | 🔄 core done | Risk in, vetted shortlist out. Measuring precision against SME labels is still open |
| 3 — Human Check | ✅ done | Accept / reject / defer per candidate, with a full audit trail |
| 4 — Threshold Engine | 🔄 core done | All four routes + validation built. Statistical route waits on observed history (Stage 6) |
| 6 — Live Tracking | 🔄 partial | Value recording, green/amber/red evaluation, the breach register and breach notification all work. Automated data feeds do not |
| 9 — Packaging | ✅ core done | REST API (18 endpoints) + consolidated docs + 371 offline assertions and a 126-check campaign |
| 5 — Sign-off | ✅ done | Five non-skippable approval gates; effective-dated, versioned approvals; superseded versions retained |
| 7, 8 | ⏳ pending | Formal UAT, pilot |

`python main.py status -v` prints this live from `steps.json`.

## Loading the library

Stage 0 is already loaded in the target environment. To rebuild from source:

```bash
python main.py setup --rebuild-library      # DESTRUCTIVE - see the warning it prints
python -m stage0_data.load_data "Data/KRI_System_Working_Set.xlsx"
python -m stage0_data.verify
```

`01_schema.sql` sets `FOREIGN_KEY_CHECKS = 0` and drops `indicator`, which
`review_decision` has a foreign key to — so a rebuild drops the parent table out from
under recorded review decisions. That is why it needs an explicit flag and a typed
confirmation, and why plain `setup` never touches it.

## Notes for anyone picking this up

- **`core/db.py` is read-only** — every statement in it is a `SELECT`. Only
  `stage3_review/store.py` and `stage4_thresholds/store.py` write, and only to their own
  stage's tables. "The agent cannot alter the library" is checkable by reading one short
  file.
- **`exports/dq_indicator_duplicates.csv` is read at runtime** by the overlap check, not
  just a report. It is git-ignored; if absent, warnings fall back to a weaker wording
  check. Rebuild with `python main.py dedupe`.
- **All 80 data owners, data sources and threshold bases are AI-suggested placeholders**
  and are stamped `** UNCONFIRMED **` wherever a reviewer sees them. Confirming them is
  Stage 1.
- **The test campaign writes to the same governance tables reviewers read**, so it removes
  its own artefacts at the end (`tests/teardown.py`, keyed on the principals it
  authenticates as — never on dates). It did not always: fourteen runs had left fourteen
  chosen thresholds behind, the newest was the *live* threshold for `IAM-RAI-020`, and it had
  raised a breach event that read as a real outstanding breach. Run with `--keep-data` to
  inspect a run's data, then `python -m tests.teardown`.
- **The whole catalogue goes into every prompt.** Fine at 80 indicators; at several
  hundred it will degrade ranking and inflate cost, so expanding coverage needs a
  narrowing step first.

## Documentation

| Document | Covers |
|---|---|
| [`Docs/IMPLEMENTATION.md`](Docs/IMPLEMENTATION.md) | architecture, the full pipeline, every table and column, inputs/outputs, diagrams, design decisions and their reasons |
| [`Docs/API.md`](Docs/API.md) | all 18 endpoints with copy-paste curl commands, request/response shapes, status codes |
| [`Docs/TEST_SUMMARY.md`](Docs/TEST_SUMMARY.md) | the test result for a business reader: what was tested, what it means, what is still open |
| [`Docs/TEST_RESULTS.md`](Docs/TEST_RESULTS.md) | the full test record - all 126 checks with every field, and how to reproduce them |
| [`Docs/COMMANDS.md`](Docs/COMMANDS.md) | **every command in one place** — all 21 CLI commands with their flags, the flat menu, all 18 API endpoints, and the commands that demonstrate each governance control |
| [`Docs/RUNBOOK.md`](Docs/RUNBOOK.md) | setup on a fresh machine, daily use, a demo script, troubleshooting |
| [`Docs/CODE_REVIEW_RESPONSE.md`](Docs/CODE_REVIEW_RESPONSE.md) | the response to the code review: what changed, the four real defects the new test suite exposed, and every command to verify them |
| [`Docs/pdf/`](Docs/pdf/) | the five documents above as blue-and-white PDFs, with the diagrams drawn as vector graphics - rebuild with `python main.py pdfs` |
| `Implementation_Overview.xlsx` | the same material as a 10-sheet workbook, rebuilt with `python main.py overview` |
