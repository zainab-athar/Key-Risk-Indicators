"""IDF-weighted text similarity - stage 1 of duplicate detection.

The whole reason this is not plain word overlap is a real false positive from this library:
"orphan accounts without HR or accountable owner link" matched "vulnerabilities without
remediation owner" on the words "without" and "owner", despite measuring completely
unrelated objects. IDF weighting is the correction, and the test below reproduces that exact
pair to prove the correction still holds.

The clearest true positive in the library is the other anchor:

    IAM-KRI-013  Privileged SESSION  monitoring coverage gap
    SOC-KRI-014  Privileged ACTIVITY monitoring coverage gap

The suite asserts the ORDERING - that the real pair outscores the false one - rather than
absolute numbers, because IDF is relative to the library and absolute scores legitimately
drift as indicators are added. A test pinned to 0.38 would fail on a healthy change.
"""
import unittest

from core import textsim


def _corpus(*texts):
    profiles = [textsim.profile(t) for t in texts]
    return profiles, textsim.build_idf(profiles)


class Normalise(unittest.TestCase):
    def test_case_and_punctuation_are_removed(self):
        self.assertEqual(textsim.normalise("Privileged, ACCESS!"), ["privileged", "access"])

    def test_stopwords_are_dropped(self):
        self.assertEqual(textsim.normalise("the number of accounts in the report"),
                         ["account", "report"])

    def test_plurals_are_folded_together(self):
        self.assertEqual(textsim.normalise("accounts"), textsim.normalise("account"))

    def test_short_words_are_dropped(self):
        self.assertEqual(textsim.normalise("an IT gap"), ["gap"])

    def test_double_s_endings_are_not_mangled(self):
        # guards against "access" -> "acces" being applied to words like "loss"/"process"
        for word in ("loss", "process", "status", "analysis"):
            self.assertEqual(textsim.normalise(word), [word],
                             f"{word!r} must not be truncated")

    def test_empty_input(self):
        self.assertEqual(textsim.normalise(""), [])
        self.assertEqual(textsim.normalise(None), [])


class Profile(unittest.TestCase):
    def test_unigrams_and_bigrams_are_both_produced(self):
        p = textsim.profile("privileged session monitoring coverage")
        self.assertIn("privileged", p["uni"])
        self.assertIn("privileged session", p["bi"])

    def test_a_single_word_has_no_bigrams(self):
        self.assertEqual(textsim.profile("privileged")["bi"], set())


class Score(unittest.TestCase):
    def test_identical_text_scores_the_maximum(self):
        profiles, idf = _corpus("privileged session monitoring coverage gap",
                                "privileged session monitoring coverage gap",
                                "unrelated training completion rate")
        self.assertEqual(textsim.score(profiles[0], profiles[1], idf), 1.0)

    def test_unrelated_text_scores_zero(self):
        profiles, idf = _corpus("privileged session monitoring", "backup restore testing")
        self.assertEqual(textsim.score(profiles[0], profiles[1], idf), 0.0)

    def test_a_real_reworded_duplicate_outscores_a_shared_vocabulary_false_positive(self):
        # the pair that motivated this module, scored against the pair that broke plain
        # overlap. The ORDERING is the assertion; absolute values drift with the library.
        texts = [
            "Privileged session monitoring coverage gap",          # 0 - real pair
            "Privileged activity monitoring coverage gap",         # 1 - real pair
            "Orphan accounts without HR or accountable owner link",  # 2 - false pair
            "Vulnerabilities without remediation owner",           # 3 - false pair
            # filler, so 'owner' and 'without' are common enough for IDF to discount them
            "Entitlements without an accountable owner",
            "Exceptions without a documented owner",
            "Findings without a remediation owner",
            "Assets without an assigned owner",
        ]
        profiles, idf = _corpus(*texts)
        real = textsim.score(profiles[0], profiles[1], idf)
        false_positive = textsim.score(profiles[2], profiles[3], idf)
        self.assertGreater(real, false_positive,
                           "a genuinely reworded duplicate must rank above two indicators "
                           "that share only library-wide filler")

    def test_shared_phrasing_is_rewarded_over_shared_words_alone(self):
        # the bigram signal: same words in the same order beats the same words scattered
        profiles, idf = _corpus("privileged session monitoring coverage",
                                "privileged session monitoring coverage",
                                "coverage privileged monitoring session")
        together = textsim.score(profiles[0], profiles[1], idf)
        scrambled = textsim.score(profiles[0], profiles[2], idf)
        self.assertGreater(together, scrambled)

    def test_an_empty_profile_scores_zero_rather_than_raising(self):
        profiles, idf = _corpus("privileged session", "")
        self.assertEqual(textsim.score(profiles[0], profiles[1], idf), 0.0)

    def test_the_score_stays_inside_zero_to_one(self):
        texts = ["privileged session monitoring coverage gap",
                 "privileged activity monitoring coverage gap",
                 "backup restore testing success rate",
                 "orphan accounts without owner"]
        profiles, idf = _corpus(*texts)
        for i, a in enumerate(profiles):
            for b in profiles[i:]:
                s = textsim.score(a, b, idf)
                self.assertGreaterEqual(s, 0.0)
                self.assertLessEqual(s, 1.0)


class Idf(unittest.TestCase):
    def test_a_common_token_weighs_less_than_a_rare_one(self):
        _, idf = _corpus("owner gap", "owner backlog", "owner coverage", "owner privileged")
        self.assertLess(idf["owner"], idf["privileged"],
                        "a token used by every indicator must not drive matches")

    def test_every_token_keeps_a_floor_weight(self):
        _, idf = _corpus("owner", "owner", "owner")
        self.assertGreaterEqual(idf["owner"], 1.0,
                                "a token in every document should still count a little")

    def test_an_unseen_token_gets_the_neutral_weight(self):
        profiles, idf = _corpus("privileged session")
        self.assertNotIn("ransomware", idf)
        # free-text risk wording legitimately uses words no indicator uses
        self.assertEqual(idf.get("ransomware", textsim.UNSEEN_IDF), textsim.UNSEEN_IDF)


class SharedTerms(unittest.TestCase):
    def test_the_rarest_shared_tokens_come_first(self):
        texts = ["privileged session monitoring owner",
                 "privileged activity monitoring owner",
                 "training owner", "backup owner", "patching owner"]
        profiles, idf = _corpus(*texts)
        terms = textsim.shared_terms(profiles[0], profiles[1], idf)
        self.assertIn("privileged", terms)
        self.assertLess(terms.index("privileged"), terms.index("owner"),
                        "the distinctive term is the one that explains the match")

    def test_the_limit_is_respected(self):
        profiles, idf = _corpus("alpha beta gamma delta epsilon zeta eta theta",
                                "alpha beta gamma delta epsilon zeta eta theta")
        self.assertLessEqual(len(textsim.shared_terms(profiles[0], profiles[1], idf, limit=3)), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
