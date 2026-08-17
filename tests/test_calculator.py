"""The deterministic statistical calculator - the arithmetic behind every computed band.

This is the file the whole "AI recommends, rules calculate" separation rests on. If these
numbers drift, a committee approves a figure nobody can re-derive, and the audit trail's
`derivation` text becomes a lie. So the expected values here are written out by hand from
the same arithmetic a reviewer would do on paper.

Three failure classes are tested explicitly, because each one has actually occurred:
  * INSUFFICIENT DATA must raise, never estimate. A "12-month baseline" computed from four
    numbers is worse than no threshold, because it looks authoritative.
  * DIRECTION must flip the multiplier. Doubling the mean is worse for a failure count but
    BETTER for a pass rate, so a naive `mean * 2` puts red above green on any
    higher-is-better metric - green precisely when the control is failing.
  * The METHOD'S WINDOW must be honoured. A 3-period rolling mean handed two years of
    history once averaged all 24 points and printed them under a 3-period label.
"""
import unittest

from stage4_thresholds import methods
from stage4_thresholds.calculator import InsufficientData, calculate


def _obs(*values, estimate=False):
    """Observations as the store returns them: oldest first, newest last."""
    return [{"value": v, "is_estimate": estimate} for v in values]


def _edges(conditions):
    return {c["band"]: (c["operator"], c["value_low"], c["value_high"]) for c in conditions}


class MeanThreeMonth(unittest.TestCase):
    def test_lower_is_better_doubles_the_mean_for_red(self):
        conditions, trace = calculate("mean_3m", _obs(10, 20, 30),
                                      methods.LOWER_IS_BETTER, "count")
        # mean of 10/20/30 = 20; green = 20, red = 40
        self.assertEqual(_edges(conditions), {
            "green": ("<=", 20.0, None),
            "amber": ("between", 20.0, 40.0),
            "red": (">", 40.0, None),
        })
        self.assertIn("mean = 20", trace, "the trace must show the arithmetic")

    def test_higher_is_better_halves_the_mean_for_red(self):
        conditions, trace = calculate("mean_3m", _obs(80, 90, 100),
                                      methods.HIGHER_IS_BETTER, "percent")
        # mean = 90; green >= 90, red < 45. Doubling here would put red at 180 - ABOVE
        # green - so the indicator would read red while performing perfectly.
        edges = _edges(conditions)
        self.assertEqual(edges["green"], (">=", 90.0, None))
        self.assertEqual(edges["red"], ("<=", 45.0, None))
        self.assertLess(edges["red"][1], edges["green"][1],
                        "for higher-is-better, red must sit BELOW green")
        self.assertIn("halved, not doubled", trace)

    def test_only_the_last_three_observations_are_used(self):
        # 24 periods of history, but the method is a THREE-period mean
        conditions, trace = calculate("mean_3m", _obs(*range(1, 25)),
                                      methods.LOWER_IS_BETTER, "count")
        # last three are 22, 23, 24 -> mean 23
        self.assertEqual(_edges(conditions)["green"], ("<=", 23.0, None))
        self.assertIn("observations (3)", trace, "the trace must not claim to have used 24")
        self.assertIn("3 most recent of 24", trace,
                      "the trace must say which window was taken and out of how many")


class MeanStandardDeviation(unittest.TestCase):
    def test_bands_are_mean_plus_one_and_two_sample_sds(self):
        values = [10, 12, 14, 10, 12, 14, 10, 12, 14, 10, 12, 14]
        conditions, trace = calculate("mean_sd_12m", _obs(*values),
                                      methods.LOWER_IS_BETTER, "count")
        edges = _edges(conditions)
        # mean = 12. SAMPLE SD (n-1 divisor, as a baseline from a sample should use):
        # squared deviations = 4x(-2)^2 + 4x0 + 4x(+2)^2 = 32, /11 = 2.909, sqrt = 1.7056
        self.assertEqual(edges["green"], ("<=", 13.71, None))    # 12 + 1.7056
        self.assertEqual(edges["red"], (">", 15.41, None))       # 12 + 2 x 1.7056
        self.assertIn("mean = 12", trace)

    def test_higher_is_better_subtracts_instead_of_adding(self):
        values = [90, 92, 94, 90, 92, 94, 90, 92, 94, 90, 92, 94]
        conditions, _ = calculate("mean_sd_12m", _obs(*values),
                                  methods.HIGHER_IS_BETTER, "percent")
        edges = _edges(conditions)
        # same spread, so the same 1.7056 SD - but SUBTRACTED, because a pass rate one SD
        # BELOW its mean is the concerning direction
        self.assertEqual(edges["green"], (">=", 90.29, None))
        # '<=' not '<': with a strict '<' the red edge itself matched no band and came back
        # UNKNOWN - see the boundary note in calculator._bands
        self.assertEqual(edges["red"], ("<=", 88.59, None))

    def test_eleven_observations_is_refused(self):
        with self.assertRaises(InsufficientData) as caught:
            calculate("mean_sd_12m", _obs(*range(11)), methods.LOWER_IS_BETTER, "count")
        self.assertEqual(caught.exception.needed, 12)
        self.assertEqual(caught.exception.got, 11)


class Percentiles(unittest.TestCase):
    def test_lower_is_better_uses_the_75th_and_90th(self):
        values = list(range(1, 13))          # 1..12
        conditions, trace = calculate("percentile_12m", _obs(*values),
                                      methods.LOWER_IS_BETTER, "count")
        edges = _edges(conditions)
        # 11 * 0.75 = 8.25 -> 9.25 ; 11 * 0.90 = 9.9 -> 10.9
        self.assertEqual(edges["green"], ("<=", 9.25, None))
        self.assertEqual(edges["red"], (">", 10.9, None))
        self.assertIn("75th", trace)

    def test_higher_is_better_uses_the_25th_and_10th(self):
        conditions, trace = calculate("percentile_12m", _obs(*range(1, 13)),
                                      methods.HIGHER_IS_BETTER, "percent")
        edges = _edges(conditions)
        self.assertEqual(edges["green"], (">=", 3.75, None))
        self.assertEqual(edges["red"], ("<=", 2.1, None))
        self.assertIn("25th", trace)


class BestObserved(unittest.TestCase):
    def test_green_holds_the_best_period_with_a_twenty_percent_tolerance(self):
        conditions, trace = calculate("best_observed", _obs(2, 8, 10, 14, 16, 20),
                                      methods.LOWER_IS_BETTER, "count")
        edges = _edges(conditions)
        # best = 2, green = 2 x 1.2 = 2.4; median of 2/8/10/14/16/20 = (10+14)/2 = 12
        self.assertEqual(edges["green"], ("<=", 2.4, None))
        self.assertEqual(edges["red"], (">", 12.0, None))
        self.assertIn("best = 2", trace)

    def test_clustered_history_falls_back_rather_than_reversing_the_bands(self):
        # every period nearly identical: best x 1.2 = 12 lands ABOVE the median of 10, so
        # the median cannot serve as the red edge without putting red below green
        conditions, trace = calculate("best_observed", _obs(10, 10, 10, 10, 11, 11),
                                      methods.LOWER_IS_BETTER, "count")
        edges = _edges(conditions)
        self.assertGreater(edges["red"][1], edges["green"][1],
                           "red must remain worse than green")
        self.assertIn("could not serve as the red edge", trace,
                      "the fallback must be stated, not applied silently")


class Refusals(unittest.TestCase):
    """Nothing here may guess. Every refusal must say what it needed."""

    def test_no_observations_at_all(self):
        with self.assertRaises(InsufficientData):
            calculate("mean_3m", [], methods.LOWER_IS_BETTER, "count")

    def test_estimates_do_not_count_towards_the_minimum(self):
        # three values, but all flagged as estimates -> nothing usable
        with self.assertRaises(InsufficientData) as caught:
            calculate("mean_3m", _obs(1, 2, 3, estimate=True),
                      methods.LOWER_IS_BETTER, "count")
        self.assertEqual(caught.exception.got, 0)

    def test_null_values_are_skipped(self):
        with self.assertRaises(InsufficientData) as caught:
            calculate("mean_3m", [{"value": 5, "is_estimate": False},
                                  {"value": None, "is_estimate": False}],
                      methods.LOWER_IS_BETTER, "count")
        self.assertEqual(caught.exception.got, 1)

    def test_unknown_method_code_is_rejected(self):
        for code in ("not_a_method", "manual_entry", "adopt_binding_rule"):
            with self.assertRaises(ValueError, msg=code):
                calculate(code, _obs(*range(20)), methods.LOWER_IS_BETTER, "count")


class MethodCatalogue(unittest.TestCase):
    """The catalogue is CLOSED - the model may only return a code that exists here."""

    def test_every_statistical_method_declares_a_window_and_a_minimum(self):
        from stage4_thresholds.calculator import CALCULATORS

        for code in CALCULATORS:
            method = methods.get(code)
            self.assertIsNotNone(method, code)
            self.assertGreaterEqual(method.min_points, 1, code)
            self.assertIsNotNone(method.window, f"{code} must declare its window")
            self.assertGreaterEqual(method.window, method.min_points,
                                    f"{code}: a window smaller than min_points would "
                                    f"discard data the method demanded")

    def test_an_unknown_code_returns_none_rather_than_improvising(self):
        self.assertIsNone(methods.get("mean_5y"))
        self.assertIsNone(methods.get(""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
