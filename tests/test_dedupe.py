"""Duplicate nomination and the profile cache behind it.

`flag_shortlist_overlaps` runs on EVERY search, and it needs IDF over the whole library -
scoring five shortlisted rows against their own vocabulary makes every term look rare and
everything look similar. So the corpus is tokenised each time, which is pure waste when the
library has not changed. The cache tests below matter more than they look: a cache keyed on
anything weaker than the catalogue's CONTENT would keep serving stale IDF after an
edit-in-place, and the symptom - a duplicate quietly stopping being flagged - is not one
anybody would think to trace back to a cache.
"""
import unittest

from stage2_search import dedupe


def _row(indicator_id, name, definition="", formula="", unit="Count", frequency="Monthly",
         departments="IAM"):
    return {"indicator_id": indicator_id, "name": name, "definition": definition,
            "formula": formula, "unit": unit, "frequency": frequency,
            "departments": departments, "indicator_type": "KRI"}


_CATALOG = [
    _row("IAM-KRI-013", "Privileged session monitoring coverage gap",
         "Privileged sessions not covered by monitoring."),
    _row("SOC-KRI-014", "Privileged activity monitoring coverage gap",
         "Privileged activity not covered by monitoring.", departments="SOC"),
    _row("IAM-KRI-020", "Orphan accounts without accountable owner",
         "Accounts with no owner link."),
    _row("VMG-KRI-004", "Vulnerabilities without remediation owner",
         "Findings with no assigned remediation owner.", departments="VMG"),
    _row("BCM-KRI-001", "Backup restore test success rate",
         "Restore tests passing.", unit="Percentage", departments="BCM"),
]


class Nominate(unittest.TestCase):
    def test_the_clearest_real_pair_is_nominated_first(self):
        nominees, _, _ = dedupe.nominate(_CATALOG, threshold=0.05)
        self.assertTrue(nominees)
        top = nominees[0]
        self.assertEqual({top["indicator_a"], top["indicator_b"]},
                         {"IAM-KRI-013", "SOC-KRI-014"},
                         "the reworded-duplicate pair must rank above everything else")

    def test_nominees_are_ordered_most_similar_first(self):
        nominees, _, _ = dedupe.nominate(_CATALOG, threshold=0.0)
        scores = [n["similarity"] for n in nominees]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_a_high_threshold_nominates_nothing(self):
        nominees, _, _ = dedupe.nominate(_CATALOG, threshold=0.95)
        self.assertEqual(nominees, [])

    def test_the_distribution_is_reported_so_a_stale_threshold_is_visible(self):
        # IDF is relative to the library, so an absolute threshold drifts as the library
        # grows; without the distribution a stale bar silently nominates nothing
        _, distribution, _ = dedupe.nominate(_CATALOG, threshold=0.05)
        for key in ("median", "p95", "p99", "max"):
            self.assertIn(key, distribution)
        self.assertGreaterEqual(distribution["max"], distribution["median"])

    def test_pairs_dropped_by_the_cap_are_counted_not_silently_discarded(self):
        nominees, _, dropped = dedupe.nominate(_CATALOG, threshold=0.0, max_pairs=2)
        self.assertEqual(len(nominees), 2)
        self.assertGreater(dropped, 0, "a silent truncation reads as 'nothing else matched'")

    def test_a_cross_department_pair_is_marked_as_such(self):
        nominees, _, _ = dedupe.nominate(_CATALOG, threshold=0.05)
        pair = next(n for n in nominees
                    if {n["indicator_a"], n["indicator_b"]} == {"IAM-KRI-013", "SOC-KRI-014"})
        self.assertTrue(pair["cross_department"],
                        "two departments measuring the same thing is the interesting case")

    def test_a_single_indicator_yields_no_pairs(self):
        nominees, _, _ = dedupe.nominate(_CATALOG[:1], threshold=0.0)
        self.assertEqual(nominees, [])

    def test_an_empty_catalogue_does_not_raise(self):
        self.assertEqual(dedupe.nominate([], threshold=0.1)[0], [])


class ProfileCache(unittest.TestCase):
    def setUp(self):
        dedupe._profile_cache.clear()

    def tearDown(self):
        dedupe._profile_cache.clear()

    def test_the_same_catalogue_returns_the_same_objects(self):
        first = dedupe.cached_profiles(_CATALOG)
        second = dedupe.cached_profiles(_CATALOG)
        self.assertIs(first[0], second[0])
        self.assertIs(first[1], second[1])

    def test_an_equal_catalogue_built_separately_still_hits(self):
        # the cache must key on CONTENT, not on the list object - the catalogue is re-read
        # from the database on every request, so it is never the same object twice
        dedupe.cached_profiles(_CATALOG)
        rebuilt = [dict(row) for row in _CATALOG]
        self.assertIs(dedupe.cached_profiles(rebuilt)[1],
                      dedupe.cached_profiles(_CATALOG)[1])

    def test_adding_an_indicator_invalidates_it(self):
        before = dedupe.cached_profiles(_CATALOG)[1]
        extended = _CATALOG + [_row("NEW-KRI-001", "Something entirely new")]
        self.assertIsNot(dedupe.cached_profiles(extended)[1], before)

    def test_editing_a_definition_in_place_invalidates_it(self):
        # the staleness that a weaker key would miss: same ids, same count, different text.
        # Stale IDF here means a duplicate quietly stops being flagged.
        before = dedupe.cached_profiles(_CATALOG)[1]
        edited = [dict(row) for row in _CATALOG]
        edited[0]["definition"] = "Completely rewritten wording about backup restores."
        after = dedupe.cached_profiles(edited)[1]
        self.assertIsNot(after, before)
        self.assertNotEqual(dedupe.cached_profiles(edited)[0]["IAM-KRI-013"]["uni"],
                            dedupe.cached_profiles(_CATALOG)[0]["IAM-KRI-013"]["uni"])

    def test_it_holds_only_the_current_generation(self):
        dedupe.cached_profiles(_CATALOG)
        dedupe.cached_profiles(_CATALOG + [_row("NEW-KRI-001", "New")])
        self.assertEqual(len(dedupe._profile_cache), 1,
                         "old generations would keep whole tokenised libraries alive")

    def test_the_cached_profiles_match_a_fresh_build(self):
        cached_profiles, cached_idf = dedupe.cached_profiles(_CATALOG)
        fresh_profiles, fresh_idf = dedupe.build_profiles(_CATALOG)
        self.assertEqual(cached_idf, fresh_idf)
        self.assertEqual(set(cached_profiles), set(fresh_profiles))


class ShortlistOverlaps(unittest.TestCase):
    def test_an_adjudicated_duplicate_is_reported_however_its_wording_scores(self):
        verdicts = {("BCM-KRI-001", "IAM-KRI-020"):
                    {"verdict": "DUPLICATE", "reason": "same measurement", "keep": "BCM-KRI-001"}}
        overlaps = dedupe.flag_shortlist_overlaps(
            ["BCM-KRI-001", "IAM-KRI-020"], _CATALOG, verdicts=verdicts)
        self.assertEqual(len(overlaps), 1)
        self.assertEqual(overlaps[0]["verdict"], "DUPLICATE")
        self.assertIn("BCM-KRI-001", overlaps[0]["note"])

    def test_an_adjudicated_distinct_pair_is_suppressed(self):
        # already judged unrelated - raising it again is a false alarm the reviewer has
        # already dismissed once
        verdicts = {("IAM-KRI-013", "SOC-KRI-014"):
                    {"verdict": "DISTINCT", "reason": "different populations", "keep": ""}}
        overlaps = dedupe.flag_shortlist_overlaps(
            ["IAM-KRI-013", "SOC-KRI-014"], _CATALOG, verdicts=verdicts)
        self.assertEqual(overlaps, [])

    def test_an_unjudged_lexical_match_is_flagged_as_suspected(self):
        overlaps = dedupe.flag_shortlist_overlaps(
            ["IAM-KRI-013", "SOC-KRI-014"], _CATALOG, threshold=0.05, verdicts={})
        self.assertEqual(len(overlaps), 1)
        self.assertEqual(overlaps[0]["verdict"], "SUSPECTED")

    def test_fewer_than_two_candidates_yields_nothing(self):
        self.assertEqual(dedupe.flag_shortlist_overlaps(["IAM-KRI-013"], _CATALOG,
                                                        verdicts={}), [])
        self.assertEqual(dedupe.flag_shortlist_overlaps([], _CATALOG, verdicts={}), [])

    def test_an_id_not_in_the_catalogue_is_skipped_rather_than_crashing(self):
        overlaps = dedupe.flag_shortlist_overlaps(
            ["IAM-KRI-013", "GHOST-KRI-999"], _CATALOG, threshold=0.0, verdicts={})
        self.assertEqual(overlaps, [])

    def test_the_band_each_side_landed_in_is_reported(self):
        bands = {"IAM-KRI-013": "recommended", "SOC-KRI-014": "weak"}
        overlaps = dedupe.flag_shortlist_overlaps(
            ["IAM-KRI-013", "SOC-KRI-014"], _CATALOG, threshold=0.05, bands=bands,
            verdicts={})
        self.assertTrue(overlaps)
        rendered = str(overlaps[0])
        self.assertIn("recommended", rendered)
        self.assertIn("weak", rendered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
