"""The closed catalogue of calculation methods. Single source of truth.

Why a closed catalogue: task 4.4 says the AI may recommend only the calculation
MODEL TYPE, never the number. That is only enforceable if the set of model types is
fixed in code. The AI is handed this list and must return one `code` from it; any
other value is rejected in recommend.py rather than passed through.

Each method also declares `min_points`, so "you chose a 12-month mean but we hold
4 observations" is caught by the engine instead of silently producing a mean of
four numbers dressed up as a year's baseline.
"""

# route values mirror threshold_proposal.route
ROUTE_BINDING = "binding"
ROUTE_ZERO_TOLERANCE = "zero_tolerance"
ROUTE_STATISTICAL = "statistical"

LOWER_IS_BETTER = "lower_is_better"
HIGHER_IS_BETTER = "higher_is_better"


class Method:
    """A calculation method.

    `window` is the number of MOST RECENT observations the method is defined over, and it
    is not the same thing as `min_points`. min_points is a floor below which the method
    refuses; window is the span it actually uses. They were conflated, so a
    "3-period rolling mean" handed 24 months of history averaged all 24 and printed them
    under a "3-period" label - a wrong threshold that looked authoritative and whose own
    trace contradicted its name. window=None means "use all available history", which is
    only correct for the rule-driven methods that do no arithmetic.
    """

    def __init__(self, code, label, route, min_points, description, ai_selectable=True,
                 window=None):
        self.code = code
        self.label = label
        self.route = route
        self.min_points = min_points
        self.description = description
        # methods the AI may NOT pick: they are decided by the binding/zero-tolerance
        # rules before the AI is consulted at all
        self.ai_selectable = ai_selectable
        self.window = window

    def __repr__(self):
        return f"Method({self.code})"


CATALOGUE = [
    # ---- decided by rule, never by the AI (tasks 4.1 / 4.2) ----
    Method("adopt_binding_rule", "Adopt the binding threshold as written",
           ROUTE_BINDING, 0,
           "The threshold is dictated by regulation, Board risk appetite, policy, a "
           "contractual SLA, or an already-approved threshold. It is adopted verbatim "
           "from the parsed structured rules - no statistics and no AI involved.",
           ai_selectable=False),
    Method("zero_tolerance", "Zero tolerance - one event is Red",
           ROUTE_ZERO_TOLERANCE, 0,
           "A confirmed fraud, data breach or regulatory breach is Red on the first "
           "event and is never averaged or smoothed. Green is zero; there is no "
           "meaningful amber for the zero-tolerance element.",
           ai_selectable=False),

    # ---- the AI may choose from these (task 4.4), engine computes (task 4.3) ----
    # window == the number of most recent observations used. The name and the window must
    # agree, or the trace contradicts the label.
    Method("mean_3m", "3-period rolling mean", ROUTE_STATISTICAL, 3,
           "Amber at the recent mean, Red at twice it. Uses the 3 most recent periods. "
           "For young or volatile metrics where a long baseline does not exist yet.",
           window=3),
    Method("mean_sd_12m", "12-period mean + standard deviation", ROUTE_STATISTICAL, 12,
           "Amber at mean + 1 SD, Red at mean + 2 SD, over the 12 most recent periods. "
           "The default for a stable metric with a year of history.", window=12),
    Method("percentile_12m", "12-period percentiles", ROUTE_STATISTICAL, 12,
           "Amber at the 75th percentile, Red at the 90th, over the 12 most recent "
           "periods. Preferred over mean+SD when the history is skewed or spiky, because "
           "a few large spikes inflate an SD.", window=12),
    Method("best_observed", "Best observed period (last 12)", ROUTE_STATISTICAL, 6,
           "Amber slightly worse than the best period achieved, Red at the median, over "
           "the 12 most recent periods. For improvement metrics where the aim is to hold "
           "a demonstrated best, not the average.", window=12),
]

BY_CODE = {m.code: m for m in CATALOGUE}
AI_SELECTABLE = [m for m in CATALOGUE if m.ai_selectable]


def get(code):
    return BY_CODE.get(code)


def ai_menu_text():
    """The method list as it is shown to the AI. Codes only - no numbers anywhere."""
    lines = []
    for m in AI_SELECTABLE:
        lines.append(f"  {m.code}  ({m.label}; needs >= {m.min_points} periods of history)\n"
                     f"      {m.description}")
    return "\n".join(lines)
