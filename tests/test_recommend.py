"""The guard that keeps the model out of the arithmetic.

`_sanitise` is belt and braces on top of a response schema with no value field. It exists
because a recommended threshold VALUE that reaches a reviewer looks like guidance, and the
whole "AI recommends, rules calculate" separation collapses the moment a committee approves
a number the model produced instead of one the engine derived.

The interesting half is what it must LET THROUGH. Masking every digit made the rationale
read as gibberish - "requires >= ## periods of history" - without making anything safer,
because counting PERIODS is legitimate context while proposing a VALUE is not. Both
behaviours are pinned here, since a regression in either direction is invisible in normal
use: too strict and the reasoning is unreadable, too loose and a number gets through.
"""
import unittest

from stage4_thresholds import methods
from stage4_thresholds.recommend import _best_supported, _history_note, _sanitise


class SanitiseMasksProposedValues(unittest.TestCase):
    def test_a_proposed_percentage_is_masked(self):
        cleaned = _sanitise("Aim for under 5% orphan accounts.")
        self.assertNotIn("5", cleaned)

    def test_a_proposed_target_is_masked(self):
        cleaned = _sanitise("A green threshold of 99.5 would be appropriate.")
        self.assertNotIn("99", cleaned)
        self.assertNotIn("5", cleaned)

    def test_several_numbers_are_all_masked(self):
        cleaned = _sanitise("Set green at 2, amber at 4 and red at 8.")
        for digit in ("2", "4", "8"):
            self.assertNotIn(digit, cleaned)

    def test_the_masking_is_visible_rather_than_the_text_being_dropped(self):
        cleaned = _sanitise("Target 5%.")
        self.assertTrue(cleaned.strip(), "the sentence must survive, just without the number")
        self.assertNotEqual(cleaned, "Target 5%.")


class SanitiseAllowsPeriodCounts(unittest.TestCase):
    def test_a_period_count_survives(self):
        for text in ("Needs 12 periods of history.",
                     "Use 3 months of observations.",
                     "At least 6 observations are required.",
                     "Based on 12 monthly data points.",
                     "Two standard deviations: mean plus 2 SD."):
            cleaned = _sanitise(text)
            self.assertEqual(cleaned, text, f"a legitimate period count was masked: {text!r}")

    def test_a_period_count_and_a_proposed_value_in_one_sentence(self):
        cleaned = _sanitise("With 12 periods available, set green at 5%.")
        self.assertIn("12 periods", cleaned, "the period count is context, not a proposal")
        self.assertNotIn("5%", cleaned, "the proposed value must still go")


class SanitiseEdgeCases(unittest.TestCase):
    def test_text_with_no_digits_is_returned_unchanged(self):
        text = "The metric is spiky, so percentiles fit better than mean plus SD."
        self.assertEqual(_sanitise(text), text)

    def test_empty_input_is_handled(self):
        for value in ("", None):
            self.assertEqual(_sanitise(value), value)


class HistoryNote(unittest.TestCase):
    def test_it_states_how_much_history_exists(self):
        note = _history_note(0, "monthly")
        self.assertIn("0", note)

    def test_it_does_not_raise_on_an_unknown_frequency(self):
        _history_note(5, None)
        _history_note(5, "fortnightly")


class BestSupportedMethod(unittest.TestCase):
    def test_no_history_still_names_the_method_that_would_apply(self):
        # NOT None: with an empty observation table the engine still blocks the proposal for
        # want of data, but the record shows which method WOULD have applied - which is what
        # Stage 6 needs to pick it up once periods start being recorded
        code = _best_supported(0)
        self.assertIsNotNone(code)
        self.assertEqual(code, min(methods.AI_SELECTABLE,
                                   key=lambda m: m.min_points).code,
                         "with no history, the least demanding method is the honest answer")

    def test_more_history_unlocks_more_demanding_methods(self):
        with_three = _best_supported(3)
        with_twelve = _best_supported(12)
        self.assertIsNotNone(with_three)
        self.assertIsNotNone(with_twelve)
        self.assertLessEqual(methods.get(with_three).min_points, 3)
        self.assertLessEqual(methods.get(with_twelve).min_points, 12)
        self.assertGreaterEqual(methods.get(with_twelve).min_points,
                                methods.get(with_three).min_points)

    def test_whatever_it_returns_is_a_real_method_code(self):
        # the catalogue is CLOSED - a code that is not in it would crash the calculator
        for count in range(0, 30):
            code = _best_supported(count)
            if code is not None:
                self.assertIsNotNone(methods.get(code), f"{count} observations -> {code}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
