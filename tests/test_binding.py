"""The checks that run BEFORE the model is asked anything - and the order they run in.

The order is the control, so it is what gets tested. A binding threshold is adopted
verbatim; a zero-tolerance one is Red on the first event; only if both decline does the
statistical route open and the model get consulted. Each detector has a specific false
positive that has actually happened, and each one is pinned here:

  detect_binding      matched any occurrence of "regulatory", so IAM-KRI-002 - whose
                      definition merely MENTIONS regulatory consequences - was classed as
                      regulation-mandated and frozen, although its basis is Historical
                      Average and it should have been computed. A false positive here is
                      worse than a false negative: it skips the calculation entirely.
  detect_zero_tolerance returned a bare boolean, so IAM-RAI-020's legitimate partition
                      ("0 privileged / 1 non-privileged") looked like a diluted
                      zero-tolerance threshold and was rejected.
  infer_direction     read the indicator's NAME, so IAM-KRI-007 "Access reviews overdue or
                      incomplete" was called lower-is-better although its bands are a
                      COMPLETION RATE where higher is better - which would have inverted
                      every band.
"""
import unittest

from stage4_thresholds import binding, methods


def _rule(band, low=None, high=None, unit="count", confidence="high", label=None,
          fragment="raw"):
    return {"band": band, "condition_seq": 1, "metric_label": label, "operator": "=",
            "value_low": low, "value_high": high, "unit": unit,
            "parse_confidence": confidence, "raw_fragment": fragment, "rule_id": 1}


class DetectBinding(unittest.TestCase):
    def test_an_sla_basis_is_binding(self):
        source, evidence = binding.detect_binding(
            {"threshold_basis": "SLA", "threshold_basis_confirmed": 1})
        self.assertEqual(source, "contract_sla")
        self.assertIn("set outside this process", evidence)

    def test_a_risk_appetite_basis_is_binding(self):
        source, _ = binding.detect_binding(
            {"threshold_basis": "Risk Appetite", "threshold_basis_confirmed": 1})
        self.assertEqual(source, "board_appetite")

    def test_historical_average_is_not_binding(self):
        # 'Historical Average' is an instruction to COMPUTE one - which is exactly what the
        # statistical route is for. Treating it as binding would skip the arithmetic.
        source, reason = binding.detect_binding(
            {"threshold_basis": "Historical Average", "threshold_basis_confirmed": 1})
        self.assertIsNone(source)
        self.assertIn("no external mandate", reason)

    def test_an_unconfirmed_basis_is_still_binding_but_flagged(self):
        # the basis column is an AI-suggested placeholder for all 80 indicators, so
        # declining to compute is the safe default - but the reviewer must be told
        source, evidence = binding.detect_binding(
            {"threshold_basis": "SLA", "threshold_basis_confirmed": 0})
        self.assertEqual(source, "contract_sla")
        self.assertIn("UNCONFIRMED", evidence)

    def test_the_word_regulatory_alone_is_not_a_mandate(self):
        # the IAM-KRI-002 regression: mentioning regulatory CONSEQUENCES is not the same as
        # a regulator setting the number
        source, _ = binding.detect_binding({
            "threshold_basis": "Historical Average",
            "name": "Privileged access recertification backlog",
            "definition": "Accounts not recertified on schedule, which can lead to "
                          "regulatory findings and reputational damage.",
        })
        self.assertIsNone(source, "a topic word must not freeze a computable threshold")

    def test_regulatory_wording_with_mandate_context_is_binding(self):
        source, evidence = binding.detect_binding({
            "threshold_basis": "Historical Average",
            "definition": "The regulator mandates a maximum tolerance of remediation "
                          "beyond the stated window.",
        })
        self.assertEqual(source, "regulation")
        self.assertIn("mandate", evidence.lower())

    def test_board_appetite_wording_in_the_text(self):
        source, _ = binding.detect_binding({
            "threshold_basis": "Historical Average",
            "definition": "Set by the Board's risk appetite for privileged access.",
        })
        self.assertEqual(source, "board_appetite")

    def test_an_empty_indicator_is_not_binding(self):
        source, reason = binding.detect_binding({})
        self.assertIsNone(source)
        self.assertIn("unset", reason)


class DetectZeroTolerance(unittest.TestCase):
    def test_a_confirmed_fraud_indicator_is_NOMINATED_not_confirmed(self):
        """Inference nominates; only an owner confirms.

        The concept paper makes the authoritative zero-tolerance catalogue a management
        decision required before production, so a keyword match is a nomination FOR that
        catalogue - never a substitute for it. Treating a text match as a policy position
        classified 55 of 80 indicators as zero-tolerance.
        """
        is_zt, evidence, scope = binding.detect_zero_tolerance(
            {"name": "Confirmed fraud events",
             "threshold_raw": "Green: 0 events | Red: any confirmed fraud"},
            [_rule("green", low=0)])
        self.assertFalse(is_zt, "a keyword match must not apply a policy nobody signed")
        self.assertTrue(binding.zero_tolerance_candidate(evidence))
        self.assertIn("subject:", evidence)

    def test_the_scope_reaches_the_bands_it_has_to_police(self):
        """Scope comes from the GREEN band's own label where there is one.

        It used to come only from prose keywords, so the scope said 'fraud' while the bands
        counted 'high-risk movers' - and the dilution guard, which compares the two, could
        never fire. That is how a threshold tolerating one confirmed event passed validation.
        """
        _, _, scope = binding.detect_zero_tolerance(
            {"name": "Privileged expired accounts",
             "threshold_raw": "Green: 0 privileged | Amber: 1 non-privileged"},
            [_rule("green", low=0, label="privileged expired accounts")])
        self.assertIn("privileged expired accounts", scope)
        # and it must match the amber band for the same population
        self.assertTrue(binding.condition_in_zero_tolerance_scope(
            {"metric_label": "privileged expired account"}, scope))

    def test_a_subject_with_no_phrasing_and_a_nonzero_green_is_not_zero_tolerance(self):
        is_zt, reason, scope = binding.detect_zero_tolerance(
            {"name": "Critical patching backlog",
             "definition": "Critical vulnerabilities open beyond the window."},
            [_rule("green", low=5)])
        self.assertFalse(is_zt)
        self.assertIn("no green band at 0", reason)
        self.assertEqual(scope, [])

    def test_phrasing_alone_without_a_subject_is_not_enough(self):
        is_zt, reason, _ = binding.detect_zero_tolerance(
            {"name": "Report submission timeliness",
             "definition": "Any late submission is counted."},
            [_rule("green", low=3)])
        self.assertFalse(is_zt)
        self.assertIn("no zero-tolerance subject", reason)

    def test_a_green_band_of_zero_can_stand_in_for_the_phrasing(self):
        """Still only enough to NOMINATE - see the test above."""
        is_zt, evidence, _ = binding.detect_zero_tolerance(
            {"name": "Privileged session gaps", "definition": "Privileged sessions."},
            [_rule("green", low=0)])
        self.assertFalse(is_zt)
        self.assertTrue(binding.zero_tolerance_candidate(evidence))
        self.assertIn("parsed green band = 0", evidence)


class OwnerValidatedZeroTolerance(unittest.TestCase):
    """An owner's decision outranks any keyword match, in both directions."""

    def setUp(self):
        self._saved = dict(binding.OWNER_VALIDATED_ZERO_TOLERANCE)

    def tearDown(self):
        binding.OWNER_VALIDATED_ZERO_TOLERANCE.clear()
        binding.OWNER_VALIDATED_ZERO_TOLERANCE.update(self._saved)

    def test_the_catalogue_is_empty_until_owners_confirm(self):
        # stated rather than pre-filled: nobody has signed off a classification yet, and
        # inventing entries would put words in an owner's mouth
        self.assertEqual(self._saved, {},
                         "entries must be added only as real owners confirm them")

    def test_a_confirmed_entry_is_used_without_any_keyword_match(self):
        binding.OWNER_VALIDATED_ZERO_TOLERANCE["OPS-KRI-050"] = {
            "scope": ["settlement"], "confirmed_by": "A. Khan, Head of STRM",
            "confirmed_on": "2026-08-01", "basis": "STRM policy 4.2",
        }
        # wording with no zero-tolerance subject and no phrasing at all
        is_zt, evidence, scope = binding.detect_zero_tolerance(
            {"indicator_id": "OPS-KRI-050", "name": "Settlement instruction accuracy"},
            [_rule("green", low=95)])
        self.assertTrue(is_zt)
        self.assertEqual(scope, ["settlement"])
        self.assertIn("OWNER-CONFIRMED", evidence)
        self.assertIn("A. Khan", evidence, "who decided must be answerable")
        self.assertIn("2026-08-01", evidence)

    def test_an_inferred_verdict_says_it_is_only_a_candidate(self):
        is_zt, evidence, _ = binding.detect_zero_tolerance(
            {"indicator_id": "IAM-KRI-099", "name": "Confirmed fraud events",
             "threshold_raw": "Green: 0 | Red: any confirmed fraud"},
            [_rule("green", low=0)])
        self.assertFalse(is_zt)
        self.assertIn("NOT CONFIRMED", evidence)
        self.assertIn("owner must add it", evidence.lower())

    def test_a_negative_verdict_also_records_that_nobody_ruled_on_it(self):
        _, evidence, _ = binding.detect_zero_tolerance(
            {"indicator_id": "BCM-KRI-001", "name": "Backup restore success rate"},
            [_rule("green", low=95)])
        self.assertIn("no owner confirmation", evidence)


class ZeroToleranceScope(unittest.TestCase):
    def test_a_condition_naming_a_scoped_subject_is_in_scope(self):
        self.assertTrue(binding.condition_in_zero_tolerance_scope(
            {"metric_label": "privileged expired accounts"}, ["privileged"]))

    def test_a_negated_population_is_a_carve_out_not_dilution(self):
        for label in ("non-privileged accounts", "non privileged accounts",
                      "accounts other than privileged", "excluding privileged accounts"):
            self.assertFalse(
                binding.condition_in_zero_tolerance_scope({"metric_label": label},
                                                          ["privileged"]),
                f"{label!r} covers a different population")

    def test_an_unlabelled_condition_is_treated_as_in_scope(self):
        # an unlabelled tolerant band on a zero-tolerance indicator is exactly the
        # ambiguity worth flagging, so silence is not the safe default
        self.assertTrue(binding.condition_in_zero_tolerance_scope({"metric_label": None},
                                                                  ["fraud"]))

    def test_an_unrelated_subject_is_out_of_scope(self):
        self.assertFalse(binding.condition_in_zero_tolerance_scope(
            {"metric_label": "training completion"}, ["fraud"]))

    def test_an_empty_scope_never_claims_a_condition(self):
        self.assertFalse(binding.condition_in_zero_tolerance_scope(
            {"metric_label": "anything at all"}, []))


class AdoptBindingConditions(unittest.TestCase):
    def test_parsed_rules_are_carried_across_unchanged(self):
        conditions = binding.adopt_binding_conditions(
            [_rule("green", low=0), _rule("red", low=1)])
        self.assertEqual([c["value_low"] for c in conditions], [0, 1])
        self.assertEqual([c["needs_human"] for c in conditions], [0, 0])

    def test_a_qualitative_rule_is_flagged_not_dropped(self):
        # "any privileged leaver access" cannot be reduced to a number, and discarding it
        # would delete the STRICTEST part of the threshold
        conditions = binding.adopt_binding_conditions(
            [_rule("red", low=None, fragment="any privileged leaver access")])
        self.assertEqual(len(conditions), 1)
        self.assertEqual(conditions[0]["needs_human"], 1)
        self.assertIn("privileged", conditions[0]["qualitative_note"])

    def test_a_low_confidence_rule_is_also_flagged(self):
        conditions = binding.adopt_binding_conditions(
            [_rule("amber", low=1, confidence="low", fragment="1 breach with evidence")])
        self.assertEqual(conditions[0]["needs_human"], 1)

    def test_no_rules_yields_no_conditions(self):
        self.assertEqual(binding.adopt_binding_conditions(None), [])
        self.assertEqual(binding.adopt_binding_conditions([]), [])


class ZeroToleranceConditions(unittest.TestCase):
    def test_green_is_zero_and_red_is_one_with_no_amber(self):
        # amber is omitted DELIBERATELY: an amber band here creates a tolerated non-zero
        # range for something the bank has said it will not tolerate
        conditions = binding.zero_tolerance_conditions()
        self.assertEqual({c["band"] for c in conditions}, {"green", "red"})
        green = next(c for c in conditions if c["band"] == "green")
        red = next(c for c in conditions if c["band"] == "red")
        self.assertEqual((green["operator"], green["value_low"]), ("=", 0))
        self.assertEqual((red["operator"], red["value_low"]), (">=", 1))
        self.assertIn("first confirmed event", red["qualitative_note"])

    def test_existing_qualitative_carve_outs_are_preserved(self):
        conditions = binding.zero_tolerance_conditions(
            [_rule("red", low=None, fragment="any privileged access")])
        carried = [c for c in conditions if c["needs_human"]]
        self.assertTrue(carried, "stricter wording must survive replacing the bands")
        self.assertIn("any privileged access", carried[0]["qualitative_note"])


class InferDirection(unittest.TestCase):
    def test_band_values_beat_the_indicator_name(self):
        # IAM-KRI-007: the NAME reads lower-is-better, the BANDS are a completion rate
        direction = binding.infer_direction(
            {"name": "Access reviews overdue or incomplete"},
            [_rule("green", low=100, unit="percent"),
             _rule("red", low=95, unit="percent")])
        self.assertEqual(direction, methods.HIGHER_IS_BETTER,
                         "the bands describe the measurement and must win")

    def test_ascending_bands_mean_lower_is_better(self):
        direction = binding.infer_direction(
            {"name": "Coverage of privileged accounts"},
            [_rule("green", low=0), _rule("red", low=5)])
        self.assertEqual(direction, methods.LOWER_IS_BETTER)

    def test_the_name_is_used_only_when_there_are_no_bands(self):
        self.assertEqual(
            binding.infer_direction({"name": "Control pass rate"}, []),
            methods.HIGHER_IS_BETTER)
        self.assertEqual(
            binding.infer_direction({"name": "Orphan account backlog"}, []),
            methods.LOWER_IS_BETTER)

    def test_a_name_with_both_signals_falls_back_to_lower_is_better(self):
        # the safe default: treating a failure count as higher-is-better would invert the
        # bands and go green while the control fails
        self.assertEqual(
            binding.infer_direction({"name": "Patch compliance rate gap"}, []),
            methods.LOWER_IS_BETTER)

    def test_an_unknown_indicator_defaults_to_lower_is_better(self):
        self.assertEqual(binding.infer_direction({}, None), methods.LOWER_IS_BETTER)


if __name__ == "__main__":
    unittest.main(verbosity=2)
