"""The quality bar that decides which candidates a reviewer is actually shown.

`_band` is the smallest function in the project with the biggest effect on what a human
sees. Both of its tests are needed and the comments explain why one alone is not enough:
the absolute floor misses padding because these scores cluster high, and the relative test
alone would wave through a shortlist of uniformly poor matches.

Also covered: `has_type_conflict`, which underpins the declared position that the
indicator_type COLUMN is authoritative and the id's middle segment is only a serial
namespace. 43 indicators in the library disagree between the two, and the report of those
conflicts is a governance deliverable - so the rule that produces it is pinned.
"""
import unittest
from dataclasses import dataclass

from stage2_search.dq import has_type_conflict, id_segment, summarise
from stage2_search.search import _band


@dataclass(frozen=True)
class _Bar:
    """Stands in for RankingSettings - the real one reads the environment."""

    min_score: float = 70.0
    relative_drop: float = 20.0


def _c(indicator_id, score):
    return {"indicator_id": indicator_id, "score": score}


class QualityBar(unittest.TestCase):
    def test_a_strong_cluster_is_all_recommended(self):
        candidates = [_c("A", 92), _c("B", 88), _c("C", 75)]
        recommended, weak = _band(candidates, _Bar())
        self.assertEqual([c["indicator_id"] for c in recommended], ["A", "B", "C"])
        self.assertEqual(weak, [])

    def test_a_score_below_the_floor_is_held_back(self):
        recommended, weak = _band([_c("A", 92), _c("B", 65)], _Bar())
        self.assertEqual([c["indicator_id"] for c in recommended], ["A"])
        self.assertIn("below the minimum bar", weak[0]["band_reason"])

    def test_a_score_too_far_below_the_top_is_held_back_even_though_it_clears_the_floor(self):
        # the padding case: 72 clears a floor of 70, but it is 20+ points off the best
        # match, so presenting it as recommended would dress up a weak candidate
        recommended, weak = _band([_c("A", 95), _c("B", 72)], _Bar())
        self.assertEqual([c["indicator_id"] for c in recommended], ["A"])
        self.assertIn("points below the top candidate", weak[0]["band_reason"])

    def test_a_uniformly_poor_shortlist_recommends_nothing(self):
        # the relative test alone would pass all of these, since they are close together
        recommended, weak = _band([_c("A", 40), _c("B", 38), _c("C", 35)], _Bar())
        self.assertEqual(recommended, [])
        self.assertEqual(len(weak), 3)

    def test_the_boundary_score_is_recommended(self):
        recommended, _ = _band([_c("A", 90), _c("B", 70)], _Bar())
        self.assertEqual([c["indicator_id"] for c in recommended], ["A", "B"],
                         "70 is exactly the floor and exactly 20 off the top - both inclusive")

    def test_an_unscored_candidate_is_never_given_the_benefit_of_the_doubt(self):
        for score in (None, "high", ""):
            recommended, weak = _band([_c("A", 95), _c("B", score)], _Bar())
            self.assertEqual([c["indicator_id"] for c in recommended], ["A"], f"score={score!r}")
            self.assertIn("no score returned", weak[0]["band_reason"])

    def test_an_empty_shortlist_is_handled(self):
        self.assertEqual(_band([], _Bar()), ([], []))

    def test_every_recommended_candidate_carries_no_reason_and_every_weak_one_does(self):
        recommended, weak = _band([_c("A", 95), _c("B", 60)], _Bar())
        self.assertTrue(all(c["band_reason"] is None for c in recommended))
        self.assertTrue(all(c["band_reason"] for c in weak),
                        "a held-back candidate must always say why")

    def test_order_within_each_band_is_preserved(self):
        candidates = [_c("A", 95), _c("B", 50), _c("C", 90), _c("D", 40)]
        recommended, weak = _band(candidates, _Bar())
        self.assertEqual([c["indicator_id"] for c in recommended], ["A", "C"])
        self.assertEqual([c["indicator_id"] for c in weak], ["B", "D"])

    def test_a_stricter_bar_holds_back_more(self):
        candidates = [_c("A", 95), _c("B", 85)]
        self.assertEqual(len(_band(candidates, _Bar(min_score=90))[0]), 1)
        self.assertEqual(len(_band(candidates, _Bar(relative_drop=5))[0]), 1)


class IdTypeConflicts(unittest.TestCase):
    """The id's middle segment is a serial namespace; the type COLUMN is authoritative."""

    def test_the_middle_segment_is_extracted(self):
        self.assertEqual(id_segment("IAM-KRI-001"), "KRI")
        self.assertEqual(id_segment("SAE-RAI-016"), "RAI")

    def test_a_malformed_id_yields_no_segment(self):
        for value in ("IAMKRI001", "IAM", "", None):
            self.assertIsNone(id_segment(value), f"input {value!r}")

    def test_agreement_is_not_a_conflict(self):
        self.assertFalse(has_type_conflict("IAM-KRI-001", "KRI"))
        self.assertFalse(has_type_conflict("IAM-RAI-020", "RAI"))

    def test_a_disagreement_is_a_conflict(self):
        # the three real examples from the library
        self.assertTrue(has_type_conflict("IAM-RAI-020", "KCI"))
        self.assertTrue(has_type_conflict("IAM-RAI-016", "KCI"))
        self.assertTrue(has_type_conflict("SAE-KRI-006", "RAI"))

    def test_case_and_whitespace_do_not_invent_a_conflict(self):
        self.assertFalse(has_type_conflict("IAM-KRI-001", " kri "))

    def test_a_missing_type_is_not_reported_as_a_conflict(self):
        # absence is a different data problem and must not be laundered into this report
        for value in (None, "", "   "):
            self.assertFalse(has_type_conflict("IAM-KRI-001", value), f"type {value!r}")

    def test_an_unparseable_id_is_not_reported_as_a_conflict(self):
        self.assertFalse(has_type_conflict("LEGACY_007", "KRI"))

    def test_the_summary_breaks_conflicts_down_by_actual_type(self):
        summary = summarise([
            {"indicator_id": "IAM-RAI-020", "id_segment_implies": "RAI",
             "authoritative_type": "KCI"},
            {"indicator_id": "IAM-RAI-016", "id_segment_implies": "RAI",
             "authoritative_type": "KCI"},
            {"indicator_id": "SAE-KRI-006", "id_segment_implies": "KRI",
             "authoritative_type": "RAI"},
        ], 80)
        self.assertEqual(summary["conflicts"], 3)
        self.assertEqual(summary["clean"], 77)
        self.assertEqual(summary["breakdown"]["RAI in id -> actually KCI"], 2)

    def test_a_missing_type_is_summarised_as_empty_rather_than_as_a_mismatch(self):
        summary = summarise([{"indicator_id": "IAM-KRI-001",
                              "id_segment_implies": "KRI",
                              "authoritative_type": None}], 80)
        self.assertIn("type column is EMPTY", " ".join(summary["breakdown"]))

    def test_an_empty_report_does_not_raise(self):
        summary = summarise([], 0)
        self.assertEqual(summary["conflicts"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
