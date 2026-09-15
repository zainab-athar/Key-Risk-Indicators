# Test summary for the business

**UC-33 · AI Agent for Indicator Identification & Threshold Recommendation**
CIB Security & Technology Risk Management · 2026-08-28 00:49

> *AI recommends. Rules calculate. Data proves. Humans approve.*

---

## What the system does

A risk manager describes a risk in plain English. The agent searches the bank's existing library of 80 risk indicators and returns a shortlist of the ones that actually measure that risk — or says plainly that none of them do. A human accepts or rejects each one, and that decision is recorded together with the evidence the machine offered at the time. For each accepted indicator the agent then derives a green/amber/red threshold, the human chooses one and sets how often the value will be recorded, and from then on each recorded value is evaluated against it.

The work it replaces is manual, slow and inconsistent: someone reading a risk, remembering which indicators exist across several departments, and setting a threshold by judgement that nobody can later reconstruct.

## The one design decision that matters

**The AI never produces a number.** It is used for the judgement it is good at — which indicator fits a risk, and which statistical *method* suits a metric — and is structurally prevented from doing the arithmetic. Every threshold figure is computed by plain, deterministic code, or copied verbatim from a mandate the bank cannot change, and each one arrives with the derivation written out so it can be re-done by hand.

That is what makes the output defensible to a committee, an auditor or a regulator. *"The model said so"* is not a derivation. This campaign tests that separation directly rather than taking it on trust.

---

## What was tested, and what came back

| Measure | Result |
|---|---|
| Checks executed | **126** |
| Passed | **126** |
| Failed | **0** |
| Pass rate | **100%** |
| Could not run | 0 |
| Independent perspectives | **15** |

15 separate perspectives, because passing one says nothing about the others. A green unit-test suite does not tell you the database enforces its own rules, and neither tells you whether the audit trail can be forged.

| Perspective | What it answers | Result |
|---|---|---|
| Build & environment | Can a fresh checkout be installed, imported and configured? | 5 PASS |
| Unit logic | Do the deterministic decision rules still behave as specified? | 13 PASS |
| Data foundation | Is the loaded library complete and trustworthy? | 7 PASS |
| Search & ranking | Does the agent recommend the right indicators, and abstain when it should? | 9 PASS |
| Human review | Is every human decision recorded with the evidence it was made on? | 2 PASS |
| Threshold engine | Are threshold numbers derived by rules rather than supplied by the model? | 8 PASS |
| Live tracking | Are recorded values evaluated correctly, and impossible ones refused? | 4 PASS |
| REST API | Does the HTTP surface expose the same pipeline, correctly? | 18 PASS |
| Security | Can the audit trail be forged, or the service abused? | 13 PASS |
| Database integrity | Does the schema refuse states the application must never store? | 5 PASS |
| Governance controls | Do the four governing guarantees actually hold? | 10 PASS |
| Deliverables | Do the documents and workbooks build? | 5 PASS |
| Resilience | Does bad or missing input produce a clear refusal rather than a wrong answer? | 13 PASS |
| Breach governance |  | 8 PASS |
| Sign-off |  | 6 PASS |

---

## The results worth a manager's attention

**1. The threshold numbers are reproducible.** The calculator was run twice on the same data and returned byte-identical output, and the same held over HTTP. Anyone can re-derive any figure the system has produced. The file that computes them cannot call a model at all — verified by inspecting the code, not assumed.

**2. It refuses rather than guessing.** All four statistical methods were confirmed to refuse outright when there is too little history, instead of producing a figure that looks authoritative and is not. Values that their own unit makes impossible — a negative count, a percentage above 100 — are rejected at entry, because a typo would otherwise sit in the history distorting every average calculated from it for a year. Genuine outliers are still accepted: a check that blocked surprising-but-real numbers would simply be worked around.

**3. The audit trail cannot be forged.** A threshold decision was submitted claiming to be from "SOMEBODY ELSE". It was recorded against the authenticated user instead. Signatures come from the credential, never from the request — because a decision log the caller can sign for anyone proves nothing about who approved what. Unauthenticated reads and writes are both refused, errors leak no internal detail, and the two expensive endpoints are rate limited per user. 23 of 23 governance and security checks passed.

**4. Nothing the model invents reaches a reviewer.** A fake model was injected that returned a fabricated indicator id alongside a real one, in response to text instructing it to ignore the library. The fabricated id was dropped and logged; only the real one survived. This is the defence that matters, and it lives in ordinary code rather than in the wording of a prompt — so it holds regardless of what the model does.

**5. The system catches a real error in the bank's own data.** One indicator's existing mandated threshold says zero privileged orphan accounts are acceptable while also tolerating one. The validator refuses it and names the contradiction rather than recording a threshold that formally tolerates something the bank has said it will not. That is a pre-existing data defect the agent surfaced, not one it created.

**6. The database refuses bad states on its own.** Four malformed threshold conditions were rejected by the database itself, and a second simultaneous "current" threshold for one indicator was refused outright. The application checks all of this too — but application checks are one code path, and a future import or a manual correction would bypass them.

---

## What this does not yet do

| Capability | Status |
|---|---|
| Recommend indicators and record decisions | **Working** |
| Derive, validate and record thresholds | **Working** |
| Record values and evaluate them against a threshold | **Working** |
| Formal sign-off of a threshold | **Not built** — every threshold is a *proposal*; nothing is active |
| Breach alerting and escalation | **Not built** — a band is reported; nothing is sent |
| Coverage beyond Security & Technology risk | **Open** — 80 indicators in one domain. Outside it the agent correctly abstains |
| Measured accuracy against an expert-labelled set | **Open** — the reason the quality bar and the abstention are enforced in code rather than trusted |

Three data findings are reported by the system rather than hidden: 43 indicators whose ID contradicts their recorded type, duplicate entries in the taxonomy, and the fact that every data owner and threshold basis in the source workbook is an unconfirmed placeholder. None was introduced here. All three need an owner to resolve, and the system refuses to treat a placeholder as a confirmed mandate in the meantime.

---

## Recommendation

The pipeline is ready for a **supervised pilot in one department**, on these terms:

1. **Set `API_KEYS` before anyone else can reach the service.** Unset, it runs open and attributes decisions to *anonymous*. The health endpoint reports this, so it is visible before exposure rather than afterwards.

2. **Run one server process.** Two pieces of state are held in memory by design; the constraint is documented and the failure it prevents is an intermittent one.

3. **Put every pilot threshold through formal sign-off.** Sign-off exists and its five gates cannot be skipped, but a threshold only becomes the rule once somebody approves it. Until then it is a proposal, and the system says so on its face.

4. **Give the three data findings an owner.** They are the bank's data, not the agent's, and they limit what any tool can do with the library.


The next increments, in value order, are two sets of DECISIONS rather than builds - confirming the zero-tolerance catalogue with owners (34 nominated, none confirmed, so no threshold may use that route today), and supplying the residual-risk consequence and second-line reviewer for the three thresholds waiting on them - then expanding the library beyond Security & Technology (Stage 1), which is what currently limits the agent's usefulness on a risk from any other domain. What remains on the code side is connecting notification to the bank's mail server and the data feeds to the source systems: both are built and configurable, and both are driven by hand today.

---

*Full evidence, including every command and its output, is in the companion document **Test results — full record** (126 checks). Reproduce with `python -m tests.campaign`.*
