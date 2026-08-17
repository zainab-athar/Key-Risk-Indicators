"""Task 4.4 - the AI recommends the calculation METHOD, and nothing else.

This is the only file in Stage 4 that talks to a model, and it is deliberately the
narrowest surface in the whole project. The AI is given:

  * what the indicator measures, its unit and frequency
  * how much history actually exists
  * the closed list of method codes from methods.py

and must return ONE code from that list plus a sentence of reasoning. It is never
shown a target number, never asked for one, and cannot supply one - the response
schema has no field for a value, and `_sanitise` strips anything numeric that arrives
anyway. The arithmetic happens in calculator.py.

Why bother with a model at all? Choosing between "mean + SD" and "percentiles" is a
judgement about the shape of a metric - whether it is stable or spiky, whether a
target is an achievement or a ceiling - and that judgement is what a model is good at.
Arithmetic is what it is bad at, so arithmetic is not its job.
"""
import re

from core.llm import make_llm
from stage4_thresholds import methods

SYSTEM_PROMPT = (
    "You advise a bank's Security & Technology Risk Management team on HOW to derive a "
    "green/amber/red threshold for a risk indicator.\n\n"
    "CRITICAL CONSTRAINT: you recommend only the CALCULATION METHOD. You must never "
    "propose a threshold value, a target, a percentage, or any number at all. A separate "
    "deterministic engine does the arithmetic so that every figure can be re-derived by "
    "hand. If you suggest numbers they will be discarded and your answer treated as "
    "invalid.\n\n"
    "Choose exactly one method_code from the list given in the user message. Base the "
    "choice on:\n"
    "  * how much history exists (never choose a method needing more periods than exist)\n"
    "  * whether the metric is likely stable (mean + SD) or spiky/skewed (percentiles)\n"
    "  * whether the aim is to hold a demonstrated best rather than an average\n\n"
    "Also state the DIRECTION: 'lower_is_better' for counts of failures, gaps, breaches "
    "and backlogs; 'higher_is_better' for pass rates, completion rates and coverage.\n\n"
    "Output STRICT JSON only, no prose:\n"
    '{"method_code": "...", "direction": "lower_is_better|higher_is_better", '
    '"rationale": "one sentence", "concerns": "optional - data quality or fit caveats"}'
)

# Counting PERIODS is legitimate context ("needs 12 periods of history"); proposing a
# VALUE is not ("aim for under 5%"). So digits attached to a period word are allowed
# through and everything else is masked. Masking a genuine period count made the
# rationale read as gibberish ("requires >= ## periods") without making anything safer.
#
# The adjectival forms matter: "12 MONTHLY data points" is the same legitimate period count
# as "12 months", but `months?\b` does not match "monthly", so that rationale came back as
# "## monthly data points" - masked for no benefit, and read as though the model had been
# caught proposing a value.
_ALLOWED_NUMBER = re.compile(
    r"\b\d+(?=\s*[-]?\s*(period|month|week|quarter|day|observation|point|sd|"
    r"standard deviation)(s|ly|ily)?\b)", re.I)
_ANY_DIGIT = re.compile(r"\d")
_PLACEHOLDER = "\x00"


def _sanitise(text):
    """Neutralise numbers the model was told not to provide.

    Belt and braces on top of the response schema having no value field. A recommended
    threshold value that reaches a reviewer looks like guidance and would undermine the
    whole AI-recommends/rules-calculate separation - so it is masked, and the masking is
    made visible rather than silently dropping the text.
    """
    if not text or not _ANY_DIGIT.search(text):
        return text
    # park the allowed period counts, mask what is left, then restore them
    parked = []

    def _park(m):
        parked.append(m.group(0))
        return _PLACEHOLDER

    staged = _ALLOWED_NUMBER.sub(_park, text)
    if not _ANY_DIGIT.search(staged):
        for value in parked:
            staged = staged.replace(_PLACEHOLDER, value, 1)
        return staged

    staged = _ANY_DIGIT.sub("#", staged)
    for value in parked:
        staged = staged.replace(_PLACEHOLDER, value, 1)
    return staged + "  [a number was removed: the AI may not propose threshold values]"


def _history_note(observation_count, frequency):
    if observation_count == 0:
        return ("NO measured history exists for this indicator yet (0 periods recorded). "
                "Methods requiring history cannot be satisfied; say so in 'concerns'.")
    return (f"{observation_count} period(s) of measured history exist "
            f"(measurement frequency: {frequency or 'unspecified'}).")


def recommend_method(indicator, observation_count, llm=None):
    """Ask the AI for a method code. Returns a dict, always with a usable method_code.

    On any failure - unparseable reply, unknown code, a code whose data requirement
    cannot be met - this falls back to the best method the available history can
    actually support, and records why. The engine must always get a defensible answer,
    and "the model returned nonsense" is not a reason to hand a reviewer nothing.
    """
    llm = llm or make_llm()

    user_prompt = (
        f"INDICATOR {indicator['indicator_id']} [{indicator.get('indicator_type')}]: "
        f"{indicator.get('name')}\n"
        f"Definition: {(indicator.get('definition') or '-').strip()}\n"
        f"Formula   : {(indicator.get('formula') or '-').strip()}\n"
        f"Unit      : {indicator.get('unit') or '-'}\n"
        f"Frequency : {indicator.get('frequency') or '-'}\n\n"
        f"HISTORY: {_history_note(observation_count, indicator.get('frequency'))}\n\n"
        f"AVAILABLE METHODS (choose exactly one method_code):\n{methods.ai_menu_text()}\n\n"
        "Return strict JSON per the required shape. Do not include any numbers."
    )

    fallback = _best_supported(observation_count)
    try:
        parsed, raw = llm.chat_json(SYSTEM_PROMPT, user_prompt, max_tokens=600)
    except Exception as exc:                                   # noqa: BLE001
        return {
            "method_code": fallback,
            "direction": None,
            "rationale": None,
            "concerns": f"AI unavailable ({type(exc).__name__}); "
                        f"fell back to the best method {observation_count} period(s) support.",
            "method_source": "rule",
            "ai_raw": None,
        }

    code = (parsed or {}).get("method_code")
    method = methods.get(code) if isinstance(code, str) else None
    concerns = _sanitise((parsed or {}).get("concerns"))

    # reject anything outside the closed catalogue, or that the AI may not select
    if method is None or not method.ai_selectable:
        return {
            "method_code": fallback,
            "direction": (parsed or {}).get("direction"),
            "rationale": _sanitise((parsed or {}).get("rationale")),
            "concerns": (f"AI returned an invalid method_code {code!r}; "
                         f"replaced with '{fallback}'. " + (concerns or "")).strip(),
            "method_source": "rule",
            "ai_raw": raw,
        }

    # the AI chose a method the data cannot support - downgrade rather than fail
    if observation_count < method.min_points:
        return {
            "method_code": fallback,
            "direction": (parsed or {}).get("direction"),
            "rationale": _sanitise((parsed or {}).get("rationale")),
            "concerns": (f"AI chose '{code}' which needs {method.min_points} periods but "
                         f"only {observation_count} exist; downgraded to '{fallback}'. "
                         + (concerns or "")).strip(),
            "method_source": "rule",
            "ai_raw": raw,
        }

    direction = (parsed or {}).get("direction")
    if direction not in (methods.LOWER_IS_BETTER, methods.HIGHER_IS_BETTER):
        direction = None                    # engine falls back to binding.infer_direction

    return {
        "method_code": code,
        "direction": direction,
        "rationale": _sanitise((parsed or {}).get("rationale")),
        "concerns": concerns,
        "method_source": "ai",
        "ai_raw": raw,
    }


def _best_supported(observation_count):
    """The richest statistical method the available history can honestly support.

    Returns the least-demanding method when there is no history at all: the engine
    still blocks the proposal for want of data, but the record then shows which method
    WOULD have applied, which is what Stage 6 needs in order to pick this up later.
    """
    supported = [m for m in methods.AI_SELECTABLE if m.min_points <= observation_count]
    if not supported:
        return min(methods.AI_SELECTABLE, key=lambda m: m.min_points).code
    return max(supported, key=lambda m: m.min_points).code
