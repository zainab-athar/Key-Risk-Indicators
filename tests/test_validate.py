"""The last gate before a threshold is recorded.

The dilution check is the single most important assertion in this file. Task 4.2 makes a
confirmed fraud or breach Red on the first event; the failure mode is that a later,
well-meaning revision adds "amber: 1-2 events" and the bank now formally tolerates two
breaches a quarter. Nothing about that looks wrong in a spreadsheet, which is exactly why
it is checked in code and why the check is tested here.

Two refinements are tested alongside it, because both were added after the naive version
rejected legitimate real thresholds:

  SCOPE     - zero tolerance applies to SUBJECTS, not whole indicators. IAM-RAI-020 is
              "green: 0 PRIVILEGED expired accounts / amber: 1 NON-privileged" - zero
              tolerance for one population plus a deliberately tolerated band for another.
              A boolean detector failed that perfectly good rule.
  AUTHORITY - you cannot dilute a figure you adopted verbatim from a regulation. On the
              binding route a graduated band is reported for confirmation, not failed.
"""
import unittest

from stage4_thresholds import validate
from stage4_thresholds.validate import FAIL, WARN, check


def _c(band, operator=None, low=None, high=None, unit="count", label=None, human=0, seq=1):
    return {"band": band, "condition_seq": seq, "metric_label": label,
            "operator": operator, "value_low": low, "value_high": high, "unit": unit,
            "join_to_next": None, "carried_from_rule_id": None,
            "qualitative_note": None, "needs_human": human}


def _severities(findings):
    return [sev for sev, _ in findings]


def _text(findings):
    return " ".join(msg for _, msg in findings)


# A proposal now carries the concept paper's minimum recommendation record (NG-03), and the
# validator reports on its completeness. These fixtures supply a COMPLETE record so that
# "does this threshold pass?" tests the bands rather than re-testing the record every time -
# `MinimumRecommendationRecord` in test_governance_rules.py covers the incomplete case.
_COMPLETE_RECORD = {
    "breach_action": "Remove the access and re-run the check.",
    "escalation_route": "IAM Forum; risk committee for Red.",
    "residual_risk_consequence": "Residual rating moves to High until cleared.",
    "breach_owner": "IAM Operations Lead",
    "second_line_reviewer": "Second Line Risk",
    "source_provenance": "Adopted from the indicator's existing threshold.",
    "next_review_date": "2027-02-24",
}


def _proposal(**overrides):
    """A proposal with a complete minimum record, plus whatever the test cares about."""
    base = dict(_COMPLETE_RECORD)
    base.update(overrides)
    return base


_INDICATOR = {"unit": "Count", "threshold_basis_confirmed": 1}

_SOUND_BANDS = [
    _c("green", "<=", 5), _c("amber", "between", 5, 10), _c("red", ">", 10),
]


class SoundThreshold(unittest.TestCase):
    def test_a_well_formed_statistical_threshold_passes(self):
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_sd_12m", "data_points_used": 12}),
            _SOUND_BANDS, _INDICATOR)
        self.assertEqual(status, "passed", _text(findings))


class MissingBands(unittest.TestCase):
    def test_no_conditions_at_all_fails_immediately(self):
        status, findings = check(_proposal(**{"direction": "lower_is_better"}), [], _INDICATOR)
        self.assertEqual(status, "failed")
        self.assertIn("No threshold conditions", _text(findings))

    def test_a_threshold_with_no_green_band_fails(self):
        status, findings = check(_proposal(**{"direction": "lower_is_better"}),
                                 [_c("red", ">", 10)], _INDICATOR)
        self.assertEqual(status, "failed")
        self.assertIn("no defined 'acceptable' state", _text(findings))

    def test_a_threshold_with_no_red_band_fails(self):
        status, findings = check(_proposal(**{"direction": "lower_is_better"}),
                                 [_c("green", "<=", 5)], _INDICATOR)
        self.assertEqual(status, "failed")
        self.assertIn("nothing would ever escalate", _text(findings))


class BandOrdering(unittest.TestCase):
    def test_lower_is_better_with_green_above_red_fails(self):
        # green <= 10 but red > 5: the indicator reads GREEN at 8 while 8 is already red
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12}),
            [_c("green", "<=", 10), _c("red", ">", 5)], _INDICATOR)
        self.assertEqual(status, "failed")
        self.assertIn("Bands out of order", _text(findings))
        self.assertIn("green while getting worse", _text(findings))

    def test_higher_is_better_with_green_below_red_fails(self):
        status, findings = check(
            _proposal(**{"direction": "higher_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12}),
            [_c("green", ">=", 80, unit="percent"), _c("red", "<", 95, unit="percent")],
            {"unit": "Percentage", "threshold_basis_confirmed": 1})
        self.assertEqual(status, "failed")
        self.assertIn("Bands out of order", _text(findings))

    def test_contiguous_bands_are_not_reported_as_ambiguous(self):
        # amber 'between 5..10' ends exactly where red '> 10' begins - the shape the
        # calculator ALWAYS produces. Comparing bare edge numbers warned "the boundary is
        # ambiguous" on every well-formed threshold, which is noise on correct output.
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_sd_12m", "data_points_used": 12}),
            _SOUND_BANDS, _INDICATOR)
        self.assertEqual(status, "passed", _text(findings))
        self.assertNotIn("ambiguous", _text(findings))

    def test_a_genuine_overlap_fails(self):
        # green '<= 10' and amber 'between 5..10' both claim 6, 7, 8, 9 and 10: the same
        # recorded value would be reported as two different bands
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12}),
            [_c("green", "<=", 10), _c("amber", "between", 5, 10), _c("red", ">", 10)],
            _INDICATOR)
        self.assertEqual(status, "failed", _text(findings))
        self.assertIn("OVERLAP", _text(findings))

    def test_a_single_shared_boundary_value_is_stated_not_failed(self):
        # the higher-is-better shape: green '>= 95' and amber 'between 90..95' share
        # exactly one value, resolved by the documented boundary convention
        status, findings = check(
            _proposal(**{"direction": "higher_is_better", "route": "statistical",
             "method_code": "mean_sd_12m", "data_points_used": 12}),
            [_c("green", ">=", 95, unit="percent"),
             _c("amber", "between", 90, 95, unit="percent"),
             _c("red", "<=", 90, unit="percent")],
            {"unit": "Percentage", "threshold_basis_confirmed": 1})
        self.assertEqual(status, "passed", _text(findings))
        self.assertIn("belongs to the better band", _text(findings))

    def test_different_units_are_not_ordered_against_each_other(self):
        # a count condition and a percent condition are different MEASUREMENTS - comparing
        # their edges would invent a contradiction in every compound threshold
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12}),
            [_c("green", "<=", 1, unit="count"),
             _c("green", "<=", 99, unit="percent"),
             _c("red", ">", 3, unit="count"),
             _c("red", ">", 100, unit="percent")], _INDICATOR)
        self.assertNotIn("Bands out of order", _text(findings))


class ZeroToleranceDilution(unittest.TestCase):
    def test_an_amber_band_tolerating_a_scoped_subject_fails(self):
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12,
             "zero_tolerance": True, "zero_tolerance_scope": ["privileged"],
             "zero_tolerance_evidence": "subject: privileged | phrasing: any"}),
            [_c("green", "=", 0, label="privileged breaches"),
             _c("amber", "between", 1, 2, label="privileged breaches"),
             _c("red", ">", 2, label="privileged breaches")],
            _INDICATOR)
        self.assertEqual(status, "failed")
        self.assertIn("ZERO-TOLERANCE DILUTION", _text(findings))

    def test_a_carve_out_for_a_negated_population_is_allowed(self):
        # the real IAM-RAI-020 shape: zero tolerance for PRIVILEGED, tolerated band for
        # NON-privileged. This must NOT fail - the earlier boolean detector rejected it.
        #
        # The method is `zero_tolerance`, not an averaging one. This fixture used to say
        # `mean_3m`, which the paper's first mandatory negative test now correctly refuses:
        # a zero-tolerance metric may not be smoothed, whatever its scope. The carve-out
        # being tested here is about the POPULATION a band covers, not the method.
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "zero_tolerance",
             "method_code": "zero_tolerance", "data_points_used": 12,
             "zero_tolerance": True, "zero_tolerance_scope": ["privileged"],
             "zero_tolerance_evidence": "subject: privileged"}),
            [_c("green", "=", 0, label="privileged expired accounts"),
             _c("amber", "=", 1, label="non-privileged expired accounts"),
             _c("red", ">", 1, label="non-privileged expired accounts")],
            _INDICATOR)
        self.assertNotEqual(status, "failed", _text(findings))
        self.assertNotIn("DILUTION", _text(findings))

    def test_a_mandated_graduated_band_is_a_warning_not_a_failure(self):
        # on the binding route the numbers came from a regulation and this engine has no
        # authority to change them, so it asks for confirmation instead of failing
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "binding",
             "zero_tolerance": True, "zero_tolerance_scope": ["privileged"],
             "zero_tolerance_evidence": "subject: privileged"}),
            [_c("green", "=", 0, label="privileged breaches"),
             _c("amber", "between", 1, 2, label="privileged breaches"),
             _c("red", ">", 2, label="privileged breaches")],
            _INDICATOR)
        self.assertEqual(status, "warnings", _text(findings))
        self.assertIn("adopted VERBATIM", _text(findings))
        self.assertNotIn("DILUTION", _text(findings))

    def test_an_unlabelled_tolerant_band_is_treated_as_in_scope(self):
        # an unlabelled tolerant band on a zero-tolerance indicator is exactly the
        # ambiguity worth flagging, so silence is not the safe default
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12,
             "zero_tolerance": True, "zero_tolerance_scope": ["fraud"]}),
            [_c("green", "=", 0), _c("amber", "=", 1), _c("red", ">", 1)], _INDICATOR)
        self.assertEqual(status, "failed")
        self.assertIn("DILUTION", _text(findings))

    def test_zero_tolerance_with_no_red_band_fails(self):
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "zero_tolerance": True,
             "zero_tolerance_scope": ["fraud"]}),
            [_c("green", "=", 0, label="fraud events")], _INDICATOR)
        self.assertEqual(status, "failed")
        self.assertIn("no red band", _text(findings))


class PercentageSanity(unittest.TestCase):
    def test_a_percentage_above_one_hundred_fails(self):
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12}),
            [_c("green", "<=", 5, unit="percent"),
             _c("red", ">", 140, unit="percent")],
            {"unit": "Percentage", "threshold_basis_confirmed": 1})
        self.assertEqual(status, "failed")
        self.assertIn("outside 0-100", _text(findings))

    def test_a_negative_percentage_fails(self):
        status, findings = check(
            _proposal(**{"direction": "higher_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12}),
            [_c("green", ">=", 90, unit="percent"),
             _c("red", "<", -5, unit="percent")],
            {"unit": "Percentage", "threshold_basis_confirmed": 1})
        self.assertEqual(status, "failed")
        self.assertIn("outside 0-100", _text(findings))


class DataAdequacy(unittest.TestCase):
    def test_the_statistical_route_with_no_observations_fails(self):
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 0}),
            _SOUND_BANDS, _INDICATOR)
        self.assertEqual(status, "failed")
        self.assertIn("zero observations", _text(findings))

    def test_thin_history_is_a_warning(self):
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 3}),
            _SOUND_BANDS, _INDICATOR)
        self.assertEqual(status, "warnings")
        self.assertIn("re-base", _text(findings))

    def test_a_hand_entered_threshold_is_exempt_from_data_adequacy(self):
        # having no observations is the entire REASON manual entry exists. Judging it by
        # the computed-band rule failed every hand-entered threshold - precisely the case
        # manual entry is for.
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "manual_entry", "data_points_used": 0}),
            _SOUND_BANDS, _INDICATOR)
        self.assertEqual(status, "warnings", _text(findings))
        self.assertNotIn(FAIL, _severities(findings))
        self.assertIn("starting point", _text(findings))


class HumanInterpretation(unittest.TestCase):
    def test_qualitative_conditions_are_reported_not_dropped(self):
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 12}),
            _SOUND_BANDS + [_c("red", label="any privileged access", human=1)],
            _INDICATOR)
        self.assertEqual(status, "warnings")
        self.assertIn("need human interpretation", _text(findings))

    def test_an_unconfirmed_mandate_is_flagged_on_the_binding_route(self):
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "binding"}),
            _SOUND_BANDS, {"unit": "Count", "threshold_basis_confirmed": 0})
        self.assertEqual(status, "warnings")
        self.assertIn("nobody has confirmed", _text(findings))


class FindingsAreComplete(unittest.TestCase):
    def test_every_problem_is_reported_not_just_the_first(self):
        # stopping at the first failure would hide the rest from whoever has to fix them
        status, findings = check(
            _proposal(**{"direction": "lower_is_better", "route": "statistical",
             "method_code": "mean_3m", "data_points_used": 0}),
            [_c("green", "<=", 200, unit="percent"),
             _c("red", ">", 5, unit="percent")],
            {"unit": "Percentage", "threshold_basis_confirmed": 1})
        self.assertEqual(status, "failed")
        self.assertGreaterEqual(_severities(findings).count(FAIL), 3,
                                f"expected several distinct failures, got: {_text(findings)}")

    def test_format_findings_renders_every_line(self):
        rendered = validate.format_findings([(FAIL, "one"), (WARN, "two")])
        self.assertIn("[FAIL] one", rendered)
        self.assertIn("[WARN] two", rendered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
