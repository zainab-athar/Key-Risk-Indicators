"""Tasks 4.1 and 4.2 - the checks that run BEFORE the AI is asked anything.

Order matters and is not negotiable:

  4.1  IS THE THRESHOLD ALREADY DICTATED?  If a regulation, the Board's risk
       appetite, a policy, a contractual SLA, or an already-approved threshold sets
       the number, then there is nothing to calculate and nothing to recommend. The
       number is adopted as written. Asking a model to suggest a method here would
       invite it to "improve" a figure the bank has no authority to move.

  4.2  IS IT ZERO TOLERANCE?  A confirmed fraud, data breach or regulatory breach is
       Red on the first event. Averaging such an indicator is how "we had three
       breaches this quarter, but the 12-month mean is 0.4, so we are amber" happens.
       Zero tolerance therefore overrides the statistical route entirely.

Only if BOTH checks decline does the statistical route open, and only then is the AI
consulted - for the method, never the number.

Everything in this module is deterministic and rule-based. No AI calls.
"""
import re

from stage4_thresholds import methods

# --- 4.1 -------------------------------------------------------------------
# indicator.threshold_basis is an enum set during Stage 0. Two of its three values
# mean "someone outside this process already set the number".
BASIS_TO_BINDING_SOURCE = {
    "SLA": "contract_sla",
    "Risk Appetite": "board_appetite",
    # 'Historical Average' is NOT binding - it is an instruction to compute one,
    # which is exactly what the statistical route is for.
}

# Wording that signals an external mandate even when the basis column says otherwise.
#
# These MUST require mandate context, not just a topic word. An earlier version matched
# any occurrence of "regulatory", which classed IAM-KRI-002 as regulation-mandated
# because its definition merely mentions regulatory consequences - freezing a threshold
# whose basis is 'Historical Average' and which should have been computed. A false
# positive here is worse than a false negative: it skips the calculation entirely.
_MANDATE_WORDS = r"(threshold|limit|tolerance|target|mandat\w*|require\w*|prescrib\w*|set by|defined by)"
POLICY_PATTERNS = [
    (rf"\b(regulator\w*|regulation|SAMA|Basel|PCI[- ]?DSS|GDPR)\b.{{0,60}}\b{_MANDATE_WORDS}\b"
     rf"|\b{_MANDATE_WORDS}\b.{{0,60}}\b(regulator\w*|regulation|SAMA|Basel|PCI[- ]?DSS|GDPR)\b",
     "regulation"),
    (r"\bboard\b.{0,25}\bappetite\b|\brisk appetite statement\b", "board_appetite"),
    (r"\bpolicy\b.{0,30}\bmandat|\bmandated by\b.{0,20}\bpolicy\b", "policy"),
    (rf"\bcontractual\b.{{0,40}}\b{_MANDATE_WORDS}\b|\bcontract\b.{{0,20}}\bSLA\b|\bOLA\b",
     "contract_sla"),
]

# --- 4.2 -------------------------------------------------------------------
# Zero tolerance is asserted from TWO independent signals, and both are recorded as
# evidence so a reviewer can disagree with the machine rather than take it on trust.
ZERO_TOLERANCE_SUBJECTS = [
    r"\bconfirmed fraud\b", r"\bfraud\b",
    r"\bdata breach\b", r"\bbreach of (customer|client|personal) data\b",
    r"\bregulatory breach\b", r"\bregulatory reportable\b",
    r"\bprivileged\b", r"\bcritical\b",
]
ZERO_TOLERANCE_PHRASING = [
    r"\bany\b", r"\bzero\b", r"\bno tolerance\b", r"\bfirst (event|instance|occurrence)\b",
]

# THE OWNER-VALIDATED CATALOGUE. Zero tolerance is a policy position - "this bank will not
# accept one of these" - and a policy position should not rest on a regex finding the word
# "critical" in a definition somebody typed. Keyword inference stays, but as the FALLBACK.
#
# Anything listed here is zero-tolerance because a named owner said so, and the entry records
# who and when so a reviewer can go back to them. Inference is what covers indicators nobody
# has ruled on yet, and it is reported as inferred so its verdict is read with the doubt it
# deserves - it is the weaker of the two signals, not an equal one.
#
# Populated as owners confirm. Empty today: no owner has signed off any classification, which
# is the truth and is better stated than papered over with entries nobody agreed to.
#
#   "IAM-KRI-009": {
#       "scope": ["privileged"],
#       "confirmed_by": "name, role",
#       "confirmed_on": "2026-08-01",
#       "basis": "STRM policy 4.2 - privileged access breaches are reportable on first event",
#   },
OWNER_VALIDATED_ZERO_TOLERANCE = {}


def _text_of(indicator):
    """Everything written about the indicator. For BINDING detection only."""
    return " ".join(str(indicator.get(k) or "") for k in
                    ("name", "definition", "threshold_raw", "trigger_action",
                     "escalation_route", "example_risk_scenario"))


# Fields that say what the indicator MEASURES. Deliberately narrower than _text_of.
_MEASURES_FIELDS = ("name", "definition", "formula", "threshold_raw")


def _measured_text(indicator):
    """What the indicator counts - the only sound basis for a zero-tolerance subject.

    THIS EXCLUDES `example_risk_scenario`, `trigger_action` and `escalation_route`, and that
    exclusion is the whole point. Those fields describe a HYPOTHETICAL consequence and where
    a breach gets escalated afterwards - not what is being measured. 76 of the 80 indicators
    mention fraud, privileged access or something critical somewhere in their illustrative
    scenario, and escalation routes routinely name the fraud or regulatory team. Scanning
    them classified 55 of 80 indicators as zero-tolerance, which is plainly wrong: the
    concept paper's zero-tolerance categories are narrow and deliberate.

    An indicator that MEASURES confirmed fraud says so in its name, definition, formula or
    threshold text. One that merely escalates to the fraud team does not.
    """
    return " ".join(str(indicator.get(k) or "") for k in _MEASURES_FIELDS)


def detect_binding(indicator):
    """Task 4.1. Returns (binding_source, evidence) or (None, reason-it-is-not).

    Checks the basis column first because it is structured, then the raw text for an
    external mandate the column may have missed.
    """
    basis = (indicator.get("threshold_basis") or "").strip()
    confirmed = indicator.get("threshold_basis_confirmed")

    source = BASIS_TO_BINDING_SOURCE.get(basis)
    if source:
        note = (f"threshold_basis = '{basis}' -> the figure is set outside this process")
        if not confirmed:
            # This matters: the basis itself is an AI-suggested placeholder for all 80
            # indicators (Stage 0 finding 6.5). Treating it as binding is still the
            # SAFE default - it declines to compute - but the reviewer must be told
            # the mandate itself is unconfirmed.
            note += ("  [threshold_basis is an UNCONFIRMED placeholder - the mandate "
                     "must be verified with the owner before sign-off]")
        return source, note

    text = _text_of(indicator)
    for pattern, src in POLICY_PATTERNS:
        m = re.search(pattern, text, flags=re.I)
        if m:
            return src, (f"matched '{m.group(0)}' in the indicator's own text -> treated "
                         f"as externally mandated ({src})")

    return None, f"threshold_basis = '{basis or 'unset'}'; no external mandate found in the text"


def detect_zero_tolerance(indicator, threshold_rules):
    """Task 4.2. Returns (is_zero_tolerance, evidence, scope).

    `scope` is the list of SUBJECTS the zero tolerance applies to - and it matters as
    much as the boolean. Real thresholds in this library are PARTITIONED, e.g.
    IAM-RAI-020:

        Green: 0 privileged or critical expired accounts
        Amber: 1 non-privileged expired account <= 5 business days
        Red:   any privileged expired account, or >1 non-privileged

    That is zero tolerance for PRIVILEGED plus a graduated, deliberately tolerated band
    for NON-PRIVILEGED. A detector that returns only True/False makes the validator
    demand the whole threshold be zero and reject a perfectly good rule. So the scope
    travels with the verdict, and validate.py only calls dilution when a tolerant band
    covers a subject inside that scope.

    TWO SOURCES, IN PRIORITY ORDER. An entry in OWNER_VALIDATED_ZERO_TOLERANCE is a decision
    a named person made and it is used as-is - no regex can overturn it, and none can
    manufacture one either. Only for indicators nobody has ruled on does this fall back to
    INFERENCE from the wording, and the evidence string says which of the two it was, so a
    keyword guess is never mistaken for a policy position.

    For the inferred path, two signals must still line up: a zero-tolerance subject, and
    either the phrasing or a parsed green band of literally zero.
    """
    validated = OWNER_VALIDATED_ZERO_TOLERANCE.get(indicator.get("indicator_id"))
    if validated:
        evidence = (f"OWNER-CONFIRMED zero tolerance - {validated.get('basis', 'no basis '
                    'recorded')} [confirmed by {validated.get('confirmed_by', 'unrecorded')}"
                    f" on {validated.get('confirmed_on', 'an unrecorded date')}]")
        return True, evidence, sorted(validated.get("scope") or [])

    # INFERENCE. Read only what the indicator MEASURES - see _measured_text.
    text = _measured_text(indicator)
    subjects = [m.group(0) for p in ZERO_TOLERANCE_SUBJECTS
                for m in [re.search(p, text, flags=re.I)] if m]
    phrasing = [m.group(0) for p in ZERO_TOLERANCE_PHRASING
                for m in [re.search(p, text, flags=re.I)] if m]

    zero_greens = [r for r in (threshold_rules or [])
                   if r.get("band") == "green" and r.get("value_low") is not None
                   and float(r["value_low"]) == 0.0]

    # The scope must be able to reach the BANDS, or the dilution guard downstream is inert.
    # A green condition sitting at exactly zero names the subject the bank is not tolerating,
    # in the same words the amber band will use - so those labels are the scope. Keyword
    # subjects from the prose are kept as supporting evidence only.
    band_scope = sorted({(r.get("metric_label") or "").strip().lower()
                         for r in zero_greens if (r.get("metric_label") or "").strip()})
    keyword_scope = sorted({s.lower() for s in subjects})
    scope = band_scope or keyword_scope

    if subjects and (phrasing or zero_greens):
        bits = ["subject: %s" % ", ".join(keyword_scope[:4])]
        if phrasing:
            bits.append(f"phrasing: {', '.join(sorted(set(p.lower() for p in phrasing))[:3])}")
        if zero_greens:
            bits.append("parsed green band = 0 for: %s" % ", ".join(band_scope[:3]))
        # CANDIDATE, not confirmed. The concept paper makes the authoritative zero-tolerance
        # catalogue a management decision required before production, so a keyword match is
        # a nomination for that catalogue - never a substitute for it. Returning False here
        # keeps the indicator on its normal route; engine.py raises the classification
        # question on the proposal instead of quietly applying a policy nobody signed.
        return False, ("CANDIDATE for zero tolerance, NOT CONFIRMED - " + " | ".join(bits)
                       + ". An owner must add it to OWNER_VALIDATED_ZERO_TOLERANCE before "
                         "the zero-tolerance route may be used."), scope

    missing = ("no zero-tolerance subject in what the indicator measures"
               if not subjects else
               "no 'any/zero/first event' phrasing and no green band at 0")
    return False, f"not zero tolerance: {missing} (and no owner confirmation on file)", []


def zero_tolerance_candidate(evidence):
    """True when the detector nominated this indicator but no owner has confirmed it.

    Distinguished from a flat 'not zero tolerance' so the proposal can carry the open
    question rather than losing it.
    """
    return str(evidence or "").startswith("CANDIDATE for zero tolerance")


# A condition whose label negates the zero-tolerance subject is a deliberate carve-out,
# not dilution: "1 NON-privileged expired account" tolerates a different population from
# the one the zero tolerance covers.
NEGATION_RE = re.compile(r"\b(non[- ]?|other than |excluding |except )", re.I)


def condition_in_zero_tolerance_scope(condition, scope):
    """Does this band condition cover a subject the zero tolerance applies to?

    Returns True only if the condition's own label names a scoped subject WITHOUT
    negating it. A condition with no label at all is treated as in scope, because an
    unlabelled tolerant band on a zero-tolerance indicator is exactly the ambiguity
    worth flagging.
    """
    if not scope:
        return False
    label = (condition.get("metric_label") or "").strip()
    if not label:
        return True
    if NEGATION_RE.search(label):
        return False

    low = label.lower()
    for subject in scope:
        subject = (subject or "").strip().lower()
        if not subject:
            continue
        # Substring either way. The scope now carries the GREEN band's own label, and the
        # amber band for the same population is usually the singular of it - "high-risk
        # movers" green against "high-risk mover" amber. Matching only one direction missed
        # exactly that case, which is how a threshold tolerating one confirmed event passed
        # validation and became the headline result.
        if subject in low or low in subject:
            return True
        if _same_subject(subject, low):
            return True
    return False


def _same_subject(a, b):
    """Do two band labels describe the same population, allowing for plural/wording drift?

    Compared on their significant words rather than as strings, because the parsed labels
    for one metric are rarely identical across bands. Deliberately strict: it requires a
    clear majority of shared words, so "high-risk movers" matches "high-risk mover" but not
    "standard movers".
    """
    stop = {"the", "of", "and", "or", "a", "an", "with", "without", "in", "to", "per",
            "total", "all", "any"}
    wa = {w.rstrip("s") for w in re.findall(r"[a-z][a-z0-9-]+", a) if w not in stop}
    wb = {w.rstrip("s") for w in re.findall(r"[a-z][a-z0-9-]+", b) if w not in stop}
    if not wa or not wb:
        return False
    shared = wa & wb
    return len(shared) >= max(1, min(len(wa), len(wb)) * 0.6)


def adopt_binding_conditions(threshold_rules):
    """Carry the parsed structured rules across UNCHANGED (method adopt_binding_rule).

    Nothing is recomputed, rounded or merged. Low-confidence and qualitative
    conditions are flagged `needs_human` rather than dropped: "any privileged leaver
    access" cannot be reduced to a number, and quietly discarding it would delete the
    strictest part of the threshold.
    """
    conditions = []
    for r in threshold_rules or []:
        qualitative = r.get("value_low") is None and r.get("value_high") is None
        low_conf = r.get("parse_confidence") == "low"
        conditions.append({
            "band": r["band"],
            "condition_seq": r.get("condition_seq") or 1,
            "metric_label": r.get("metric_label"),
            "operator": r.get("operator"),
            "value_low": r.get("value_low"),
            "value_high": r.get("value_high"),
            "unit": r.get("unit"),
            "join_to_next": r.get("join_to_next"),
            "carried_from_rule_id": r.get("rule_id"),
            "qualitative_note": (r.get("raw_fragment") if (qualitative or low_conf) else None),
            "needs_human": 1 if (qualitative or low_conf) else 0,
        })
    return conditions


def zero_tolerance_conditions(existing_rules=None):
    """Bands for the zero-tolerance route: Green = 0, Red >= 1. No amber.

    Amber is omitted deliberately, not forgotten. An amber band on a zero-tolerance
    indicator is the dilution task 4.5 warns about - it creates a tolerated non-zero
    range for something the bank has said it will not tolerate. validate.py fails any
    proposal that reintroduces one.

    Any qualitative carve-outs already present in the parsed rules are carried over so
    stricter wording ("any privileged access") is not lost by replacing the bands.
    """
    conditions = [
        {"band": "green", "condition_seq": 1, "metric_label": "confirmed events",
         "operator": "=", "value_low": 0, "value_high": None, "unit": "count",
         "join_to_next": None, "carried_from_rule_id": None,
         "qualitative_note": None, "needs_human": 0},
        {"band": "red", "condition_seq": 1, "metric_label": "confirmed events",
         "operator": ">=", "value_low": 1, "value_high": None, "unit": "count",
         "join_to_next": None, "carried_from_rule_id": None,
         "qualitative_note": "Zero tolerance: Red on the first confirmed event. "
                             "Never averaged or smoothed.",
         "needs_human": 0},
    ]
    for r in existing_rules or []:
        if r.get("value_low") is None and r.get("value_high") is None and r.get("raw_fragment"):
            conditions.append({
                "band": r["band"], "condition_seq": 90,
                "metric_label": r.get("metric_label"),
                "operator": None, "value_low": None, "value_high": None,
                "unit": None, "join_to_next": None,
                "carried_from_rule_id": r.get("rule_id"),
                "qualitative_note": f"carried from the existing threshold: {r['raw_fragment']}",
                "needs_human": 1,
            })
    return conditions


def infer_direction(indicator, threshold_rules=None):
    """Which way is good? Gets the bands the right way round.

    Getting this backwards produces a threshold that goes green precisely when the
    control is failing, so direction is derived from the strongest available evidence and
    always shown to the reviewer.

    EXISTING BAND VALUES BEAT THE NAME. IAM-KRI-007 is called "Access reviews overdue or
    incomplete" - which reads as lower-is-better - but its threshold is written as
    "green: 100% complete / red: <95%", i.e. a completion rate where higher is better.
    The name describes the problem; the bands describe the measurement, and the bands
    win. Name keywords are only a fallback for indicators with no parsed bands.
    """
    # --- strongest evidence: how the existing bands are actually ordered ---
    by_unit = {}
    for r in threshold_rules or []:
        if r.get("value_low") is None or r.get("band") not in ("green", "red"):
            continue
        by_unit.setdefault(r.get("unit") or "?", {}).setdefault(r["band"], []).append(
            float(r["value_high"] if r.get("value_high") is not None else r["value_low"]))

    for edges in by_unit.values():
        if "green" in edges and "red" in edges:
            green, red = max(edges["green"]), max(edges["red"])
            if green > red:
                return methods.HIGHER_IS_BETTER    # green sits above red -> more is good
            if green < red:
                return methods.LOWER_IS_BETTER

    # --- fallback: wording ---
    return direction_from_wording(indicator)


# The wording signals, named so the data-quality check can reuse exactly the same rule the
# engine uses. Two copies of this list would drift and the conflict report would then
# disagree with the thresholds it is reporting on.
HIGHER_IS_BETTER_WORDS = ["pass rate", "completion rate", "coverage of", "% complete",
                          "success rate", "compliance rate", "on time", "adherence",
                          "completeness", "% of critical", "complete"]
LOWER_IS_BETTER_WORDS = ["gap", "overdue", "breach", "failure", "backlog", "orphan",
                         "exception", "drift", "unassigned", "missing", "not ", "without",
                         "past expiry", "aging", "reopened", "false positive", "incomplete"]


def direction_from_wording(indicator, extra_text=""):
    """Direction implied by how the indicator is DESCRIBED, ignoring its bands."""
    text = " ".join(str(indicator.get(k) or "") for k in ("name", "formula")).lower()
    text = (text + " " + str(extra_text or "")).lower()
    higher = any(k in text for k in HIGHER_IS_BETTER_WORDS)
    lower = any(k in text for k in LOWER_IS_BETTER_WORDS)
    if higher and not lower:
        return methods.HIGHER_IS_BETTER
    return methods.LOWER_IS_BETTER


def direction_from_bands(threshold_rules):
    """Direction implied by the ORDER of the parsed bands, or None if they do not say.

    Split out from infer_direction so the two signals can be compared. Where they
    disagree, one of them is describing a different metric from the other - which is a data
    defect worth reporting, not something to silently resolve.
    """
    by_unit = {}
    for r in threshold_rules or []:
        if r.get("value_low") is None or r.get("band") not in ("green", "red"):
            continue
        by_unit.setdefault(r.get("unit") or "?", {}).setdefault(r["band"], []).append(
            float(r["value_high"] if r.get("value_high") is not None else r["value_low"]))
    for edges in by_unit.values():
        if "green" in edges and "red" in edges:
            green, red = max(edges["green"]), max(edges["red"])
            if green > red:
                return methods.HIGHER_IS_BETTER
            if green < red:
                return methods.LOWER_IS_BETTER
    return None
