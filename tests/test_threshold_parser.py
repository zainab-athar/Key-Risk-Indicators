"""The Stage 0 threshold parser, including the five real examples it was built against.

Those five strings used to live in a `__main__` block that printed its output for a human
to eyeball. Printing is not a test: nobody re-reads it, and a regression that changed
`between 1 and 3` into two separate conditions would have printed happily. They are
assertions now, so the parser's behaviour on the hardest real wording in the library is
pinned.

The cases that matter most are the ones where the obvious implementation is wrong:
  * ' or ' appears INSIDE metric names ("critical or privileged orphan accounts"), so the
    parser must anchor on numbers and never split on the connective;
  * a compound band mixes units - "1 account (count) OR <=1% breach (percent)";
  * a qualitative rider ("any privileged leaver access") must downgrade confidence rather
    than be silently dropped.
"""
import unittest

from stage0_data.threshold_parser import (parse_band, parse_threshold, _detect_unit,
                                          _is_qualitative, _normalise_words)


def _tuples(rows):
    """The parts of each row a change would break, in a form that reads in a diff."""
    return [(r["band"], r["condition_seq"], r["operator"], r["value_low"], r["value_high"],
             r["unit"], r["join_to_next"], r["parse_confidence"], r["metric_label"])
            for r in rows]


class ParseThresholdWorkedExamples(unittest.TestCase):
    """The five real threshold strings, asserted condition by condition."""

    def test_leaver_accounts_mixes_units_in_one_amber_band(self):
        rows = parse_threshold(
            "Green: 0 active leaver accounts beyond SLA | Amber: 1 active leaver account "
            "beyond SLA or ≤1% non-critical breach | Red: >1 active leaver account beyond "
            "SLA or any privileged leaver access")
        self.assertEqual(_tuples(rows), [
            ("green", 1, "=",  0.0, None, "count",   None, "high",
             "active leaver accounts beyond SLA"),
            # amber holds TWO conditions in DIFFERENT units, joined by OR
            ("amber", 1, "=",  1.0, None, "count",   "OR", "high",
             "active leaver account beyond SLA"),
            ("amber", 2, "<=", 1.0, None, "percent", None, "high", "non-critical breach"),
            # "any privileged leaver access" cannot be reduced to a number -> low confidence
            ("red",   1, ">",  1.0, None, "count",   None, "low",
             "active leaver account beyond SLA or any privileged leaver access"),
        ])

    def test_orphan_accounts_keeps_or_inside_the_metric_name(self):
        rows = parse_threshold(
            "Green: 0 critical or privileged orphan accounts and ≤1% total orphan accounts "
            "| Amber: 1 critical or privileged orphan account or >1% to 3% total orphan "
            "accounts | Red: >1 critical/privileged orphan account or >3% total orphan "
            "accounts")
        self.assertEqual(_tuples(rows), [
            # the ' or ' in "critical or privileged" is part of the NAME, not a connective
            ("green", 1, "=",       0.0, None, "count",   "AND", "high",
             "critical or privileged orphan accounts"),
            ("green", 2, "<=",      1.0, None, "percent", None,  "high",
             "total orphan accounts"),
            ("amber", 1, "=",       1.0, None, "count",   "OR",  "high",
             "critical or privileged orphan account"),
            # ">1% to 3%" is ONE range condition, not two
            ("amber", 2, "between", 1.0, 3.0,  "percent", None,  "high",
             "total orphan accounts"),
            ("red",   1, ">",       1.0, None, "count",   "OR",  "high",
             "critical/privileged orphan account"),
            ("red",   2, ">",       3.0, None, "percent", None,  "high",
             "total orphan accounts"),
        ])

    def test_coverage_rate_reads_as_percentages_throughout(self):
        rows = parse_threshold(
            "Green: ≥99% total coverage and 100% privileged/remote coverage | Amber: 95% "
            "to <99% total coverage or any approved exception past review date | "
            "Red: <95% total coverage")
        self.assertEqual(_tuples(rows), [
            ("green", 1, ">=",      99.0,  None, "percent", "AND", "high",
             "total coverage"),
            ("green", 2, "=",       100.0, None, "percent", None,  "high",
             "privileged/remote coverage"),
            # "any approved exception past review date" is qualitative -> low confidence
            ("amber", 1, "between", 95.0,  99.0, "percent", None,  "low",
             "total coverage or any approved exception past review date"),
            ("red",   1, "<",       95.0,  None, "percent", None,  "high",
             "total coverage"),
        ])

    def test_spelled_out_one_becomes_a_number(self):
        rows = parse_threshold(
            "Green: 100% reviewed and reset within SLA | Amber: One non-critical review "
            "breach with compensating evidence | Red: >1 breach or any privileged/high-risk "
            "breach")
        self.assertEqual(_tuples(rows), [
            ("green", 1, "=", 100.0, None, "percent", None, "high",
             "reviewed and reset within SLA"),
            # "One" -> 1, but "with compensating evidence" keeps it low confidence
            ("amber", 1, "=", 1.0,   None, "count",   None, "low",
             "non-critical review breach with compensating evidence"),
            ("red",   1, ">", 1.0,   None, "count",   None, "low",
             "breach or any privileged/high-risk breach"),
        ])

    def test_plain_numeric_range_across_all_three_bands(self):
        rows = parse_threshold(
            "Green: 0 high-risk entitlements without owner | Amber: 1 to 3 high-risk "
            "entitlements without owner | Red: >3 high-risk entitlements without owner")
        self.assertEqual(_tuples(rows), [
            ("green", 1, "=",       0.0, None, "count", None, "high",
             "high-risk entitlements without owner"),
            ("amber", 1, "between", 1.0, 3.0,  "count", None, "high",
             "high-risk entitlements without owner"),
            ("red",   1, ">",       3.0, None, "count", None, "high",
             "high-risk entitlements without owner"),
        ])


class ParseThresholdFailurePaths(unittest.TestCase):
    """What happens when the input is not the clean case. Nothing may be invented."""

    def test_empty_input_yields_no_rows(self):
        for value in ("", "   ", None):
            self.assertEqual(parse_threshold(value), [], f"input {value!r}")

    def test_band_with_no_number_is_kept_as_low_confidence_text(self):
        rows = parse_threshold("Green: fully compliant | Red: any material breach")
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertIsNone(row["operator"], "no operator may be guessed")
            self.assertIsNone(row["value_low"], "no value may be invented")
            self.assertEqual(row["parse_confidence"], "low")
            self.assertTrue(row["raw_fragment"], "the original wording must be retained")

    def test_unlabelled_segment_is_flagged_rather_than_assigned_a_band(self):
        rows = parse_threshold("something nobody labelled with a band")
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["band"], "a band must never be guessed")
        self.assertEqual(rows[0]["parse_confidence"], "low")

    def test_missing_band_segments_are_simply_absent(self):
        rows = parse_threshold("Green: 0 breaches")
        self.assertEqual({r["band"] for r in rows}, {"green"})

    def test_case_and_dash_separators_are_tolerated(self):
        rows = parse_threshold("GREEN - 0 gaps | red - >5 gaps")
        self.assertEqual([(r["band"], r["operator"], r["value_low"]) for r in rows],
                         [("green", "=", 0.0), ("red", ">", 5.0)])


class UnitDetection(unittest.TestCase):
    def test_percent_sign_wins(self):
        self.assertEqual(_detect_unit("<=1% of accounts"), "percent")

    def test_business_days_and_hours(self):
        self.assertEqual(_detect_unit("within 5 business days"), "days")
        self.assertEqual(_detect_unit("within 24 hours"), "hours")

    def test_bare_number_defaults_to_count(self):
        self.assertEqual(_detect_unit("3 orphan accounts"), "count")


class Helpers(unittest.TestCase):
    def test_spelled_out_numbers(self):
        self.assertEqual(_normalise_words("One breach"), "1 breach")
        self.assertEqual(_normalise_words("Zero breaches"), "0 breaches")

    def test_qualitative_markers(self):
        self.assertTrue(_is_qualitative("any privileged access"))
        self.assertTrue(_is_qualitative("with compensating controls"))
        self.assertFalse(_is_qualitative("3 orphan accounts"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
