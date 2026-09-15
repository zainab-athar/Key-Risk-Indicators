"""Rejecting recorded values that their own unit makes impossible.

An observation is not just displayed - it feeds the statistical calculator. A typo'd -12 or
a 3000% sits in the history for twelve periods pulling every mean and standard deviation
computed from it, and by the time the threshold looks wrong the cause is a year old and
nobody connects the two. So it is refused at entry.

The line is drawn at IMPOSSIBLE, not at SURPRISING. A count of 4,000 breaches is alarming
but it is a real number somebody may need to record; a count of -4 is not a measurement at
all. A check that rejected outliers would train people to work around it.
"""
import unittest

from stage6_tracking.store import check_value


class ValidValues(unittest.TestCase):
    def test_ordinary_counts_are_accepted(self):
        for value in (0, 1, 7, 4000, 12.5):
            self.assertIsNone(check_value(value, "count"), f"count {value}")

    def test_the_whole_percentage_range_is_accepted(self):
        for value in (0, 0.5, 50, 99.99, 100):
            self.assertIsNone(check_value(value, "percent"), f"percent {value}")

    def test_elapsed_time_is_accepted(self):
        self.assertIsNone(check_value(0, "days"))
        self.assertIsNone(check_value(36.5, "hours"))

    def test_a_large_but_real_count_is_not_treated_as_an_error(self):
        # deliberately NOT rejected - an outlier is a reviewer's judgement, not the
        # database's, and a check that blocked them would just get worked around
        self.assertIsNone(check_value(999999, "count"))

    def test_an_unknown_unit_is_not_second_guessed(self):
        # only units whose bounds are actually known are enforced
        for unit in ("ratio", "other", "", None):
            self.assertIsNone(check_value(-5, unit), f"unit {unit!r}")

    def test_the_unit_is_matched_case_insensitively(self):
        self.assertIsNotNone(check_value(-1, "Count"))
        self.assertIsNotNone(check_value(150, " PERCENT "))


class ImpossibleValues(unittest.TestCase):
    def test_a_negative_count_is_refused(self):
        problem = check_value(-4, "count")
        self.assertIsNotNone(problem)
        self.assertIn("cannot be negative", problem)

    def test_a_percentage_above_one_hundred_is_refused(self):
        problem = check_value(3000, "percent")
        self.assertIsNotNone(problem)
        self.assertIn("between 0 and 100", problem)

    def test_a_negative_percentage_is_refused(self):
        self.assertIsNotNone(check_value(-0.1, "percent"))

    def test_negative_elapsed_time_is_refused(self):
        self.assertIsNotNone(check_value(-1, "days"))
        self.assertIsNotNone(check_value(-1, "hours"))

    def test_the_message_suggests_the_likely_fix(self):
        # a bare "invalid" leaves the person guessing; a ratio recorded as a percent is the
        # common cause and worth naming
        self.assertIn("ratio", check_value(250, "percent"))


class NonNumbers(unittest.TestCase):
    def test_a_missing_value_is_refused(self):
        self.assertIsNotNone(check_value(None, "count"))

    def test_text_is_refused(self):
        problem = check_value("about twelve", "count")
        self.assertIn("not a number", problem)

    def test_a_numeric_string_is_accepted(self):
        # the CLI already converts, but the API and any future importer may not
        self.assertIsNone(check_value("12", "count"))

    def test_nan_and_infinity_are_refused(self):
        # both survive float() and would poison every mean computed afterwards
        for value in (float("nan"), float("inf"), float("-inf")):
            problem = check_value(value, "count")
            self.assertIsNotNone(problem, f"{value} was accepted")
            self.assertIn("finite", problem)


class RecordValueRaises(unittest.TestCase):
    def test_the_writer_refuses_rather_than_relying_on_its_callers(self):
        # both the CLI and the API check first for a better message, but the store is the
        # last line - nothing should be able to write an impossible value by another path
        from stage6_tracking.store import ImpossibleValue, record_value

        with self.assertRaises(ImpossibleValue):
            record_value(None, "IAM-KRI-001", "2026-01-31", -5, "count")


if __name__ == "__main__":
    unittest.main(verbosity=2)
