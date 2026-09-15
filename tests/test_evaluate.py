"""Which band a recorded value falls into - the Stage 6 verdict.

Every assertion here guards against one of two opposite errors, both of which have real
consequences:

  REPORTING GREEN WHEN IT IS NOT. A value that satisfies both amber and red must be
  reported RED. A value in a unit the bands do not describe must be UNKNOWN, never green.

  REPORTING UNKNOWN WHEN THE ANSWER IS KNOWN. IAM-RAI-020's red is "> 1 non-privileged
  expired account, OR any privileged expired account". The whole condition used to be
  skipped because of the qualitative rider, so a recorded 3 against "red if > 1" came back
  UNKNOWN - a real breach presented as unclassifiable. The numeric half is now evaluated
  and the rider reported separately.
"""
import unittest

from stage6_tracking.evaluate import evaluate, _matches


def _c(band, operator, low, high=None, unit="count", label=None, human=0):
    return {"band": band, "operator": operator, "value_low": low, "value_high": high,
            "unit": unit, "metric_label": label, "needs_human": human}


_ASCENDING = [                       # lower is better: green low, red high
    _c("green", "<=", 5), _c("amber", "between", 5, 10), _c("red", ">", 10),
]
_DESCENDING = [                      # higher is better: green high, red low
    _c("green", ">=", 95, unit="percent"),
    _c("amber", "between", 90, 95, unit="percent"),
    _c("red", "<=", 90, unit="percent"),
]


class LowerIsBetterBands(unittest.TestCase):
    def test_values_land_in_the_expected_bands(self):
        for value, expected in ((0, "green"), (5, "green"), (5.5, "amber"), (10, "amber"),
                                (10.5, "red"), (100, "red")):
            band, detail = evaluate(_ASCENDING, value, "count")
            self.assertEqual(band, expected, f"{value} -> {band} ({detail})")

    def test_the_boundary_value_goes_to_the_better_band(self):
        # green is "<= 5" and amber is "between 5 and 10" (exclusive at the low end), so 5
        # is green. Asserted because a silent flip here changes a reported status.
        self.assertEqual(evaluate(_ASCENDING, 5, "count")[0], "green")


class HigherIsBetterBands(unittest.TestCase):
    def test_values_land_in_the_expected_bands(self):
        for value, expected in ((100, "green"), (95, "green"), (92, "amber"),
                                (90, "red"), (89.9, "red"), (0, "red")):
            band, detail = evaluate(_DESCENDING, value, "percent")
            self.assertEqual(band, expected, f"{value} -> {band} ({detail})")

    def test_the_computed_green_edge_is_reported_green_not_amber(self):
        # green '>= 95' and amber 'between 90..95' both claim exactly 95, and worst-band-
        # wins used to hand it to amber - so a pass rate sitting exactly on its own target
        # was reported as a warning. The boundary convention gives it to the better band.
        band, detail = evaluate(_DESCENDING, 95, "percent")
        self.assertEqual(band, "green", detail)

    def test_the_red_edge_is_not_a_gap(self):
        # with red '< 90' the value 90 matched no band at all and came back UNKNOWN
        self.assertEqual(evaluate(_DESCENDING, 90, "percent")[0], "red")


class TheWorstMatchWins(unittest.TestCase):
    def test_a_value_satisfying_amber_and_red_is_reported_red(self):
        overlapping = [_c("green", "<=", 5), _c("amber", ">", 5), _c("red", ">", 10)]
        band, detail = evaluate(overlapping, 20, "count")
        self.assertEqual(band, "red", detail)


class UnitHandling(unittest.TestCase):
    def test_a_value_in_an_undescribed_unit_is_unknown_not_green(self):
        band, detail = evaluate(_ASCENDING, 3, "percent")
        self.assertEqual(band, "UNKNOWN")
        self.assertIn("no condition matches the recorded unit", detail)

    def test_only_conditions_in_the_matching_unit_are_used(self):
        # a compound band: 1 account (count) OR <=1% breach (percent). A recorded COUNT
        # must be judged against the count condition alone.
        compound = [
            _c("green", "=", 0, unit="count", label="leaver accounts"),
            _c("green", "<=", 1, unit="percent", label="non-critical breach"),
            _c("red", ">", 1, unit="count", label="leaver accounts"),
        ]
        band, detail = evaluate(compound, 3, "count")
        self.assertEqual(band, "red")
        self.assertIn("leaver accounts", detail)

    def test_no_declared_unit_evaluates_everything(self):
        self.assertEqual(evaluate(_ASCENDING, 20, None)[0], "red")


class NeedsHumanConditions(unittest.TestCase):
    def test_the_numeric_half_of_a_qualitative_condition_is_still_evaluated(self):
        # the IAM-RAI-020 regression: "> 1 non-privileged, or any privileged" carries a
        # usable numeric rule AND a rider. Skipping the whole condition reported UNKNOWN
        # for a value of 3 - a breach presented as unclassifiable.
        conditions = [
            _c("green", "=", 0, label="privileged expired accounts"),
            _c("red", ">", 1, label="non-privileged expired accounts, or any privileged",
               human=1),
        ]
        band, detail = evaluate(conditions, 3, "count")
        self.assertEqual(band, "red", detail)
        self.assertIn("need a human check", detail,
                      "the rider must still be surfaced, not swallowed")

    def test_a_condition_with_no_numeric_rule_at_all_is_only_reported(self):
        conditions = [_c("green", None, None, label="fully compliant", human=1),
                      _c("red", None, None, label="any material breach", human=1)]
        band, detail = evaluate(conditions, 3, "count")
        self.assertEqual(band, "UNKNOWN", "nothing may be guessed from qualitative text")
        self.assertIn("need a human", detail)


class Refusals(unittest.TestCase):
    def test_no_value_recorded(self):
        self.assertEqual(evaluate(_ASCENDING, None)[0], "UNKNOWN")

    def test_no_conditions_to_evaluate_against(self):
        band, detail = evaluate([], 5)
        self.assertEqual(band, "UNKNOWN")
        self.assertIn("no threshold conditions", detail)

    def test_a_gap_between_bands_is_named_as_a_gap(self):
        # green "<= 5" and red "> 10" with no amber: 7 matches nothing. Reporting green
        # would be wrong and reporting red would be wrong, so the GAP is reported.
        band, detail = evaluate([_c("green", "<=", 5), _c("red", ">", 10)], 7, "count")
        self.assertEqual(band, "UNKNOWN")
        self.assertIn("gap", detail)


class ConditionMatching(unittest.TestCase):
    def test_every_operator(self):
        cases = [
            ("=", 5, None, 5, True), ("=", 5, None, 6, False),
            (">", 5, None, 6, True), (">", 5, None, 5, False),
            (">=", 5, None, 5, True), (">=", 5, None, 4, False),
            ("<", 5, None, 4, True), ("<", 5, None, 5, False),
            ("<=", 5, None, 5, True), ("<=", 5, None, 6, False),
            # 'between' is exclusive at the low edge so it does not overlap the band below
            ("between", 5, 10, 5, False), ("between", 5, 10, 5.1, True),
            ("between", 5, 10, 10, True), ("between", 5, 10, 10.1, False),
            # reversed bounds are tolerated rather than silently returning False
            ("between", 10, 5, 7, True),
        ]
        for operator, low, high, value, expected in cases:
            result = _matches({"operator": operator, "value_low": low, "value_high": high},
                              value)
            self.assertIs(result, expected, f"{value} {operator} {low}..{high}")

    def test_unevaluable_conditions_return_none_not_false(self):
        # None means "could not decide"; False would mean "decided: does not match", and
        # conflating them is how a missing operator becomes a green light
        self.assertIsNone(_matches({"operator": None, "value_low": 5}, 3))
        self.assertIsNone(_matches({"operator": ">", "value_low": None}, 3))
        self.assertIsNone(_matches({"operator": "between", "value_low": 5,
                                    "value_high": None}, 7))
        self.assertIsNone(_matches({"operator": "~=", "value_low": 5}, 5))


class Formatting(unittest.TestCase):
    def test_a_decimal_column_value_reads_as_an_integer(self):
        # DECIMAL(18,4) renders as "4.0000", which reads as a measurement to four decimal
        # places rather than the integer 4 that was entered
        _, detail = evaluate(_ASCENDING, 20.0, "count")
        self.assertIn("20 satisfies", detail)
        self.assertNotIn("20.0000", detail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
