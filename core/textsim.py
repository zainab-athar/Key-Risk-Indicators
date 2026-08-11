"""Dependency-free text similarity, used by duplicate detection.

Why not plain word overlap: the indicator library reuses a small stock of
generic risk vocabulary - "coverage", "overdue", "owner", "gap", "rate" - so
raw overlap pairs up indicators that share only that vocabulary. A real example
from this library: "orphan accounts without HR or accountable owner link"
matched "vulnerabilities without remediation owner" on the words "without" and
"owner", despite measuring completely unrelated objects.

Two corrections applied here:
  * IDF weighting - a token counts for less the more indicators use it, so
    library-wide filler ("owner", "overdue") stops driving matches.
  * a bigram signal - rewards genuine phrase reuse, which is what an actual
    reworded duplicate looks like ("privileged session monitoring coverage gap"
    vs "privileged activity monitoring coverage gap").

Everything here is stdlib only - no numpy/sklearn - to keep the agent's
install footprint as it is.
"""
import math
import re

_WORD_RE = re.compile(r"[a-z][a-z0-9]*")

# Deliberately short: only words that carry no risk meaning at all. Domain
# filler like "overdue" is handled by IDF, not by this list, because in a
# library about overdue things "overdue" is filler - a judgement we want made
# from the data rather than hardcoded.
STOPWORDS = frozenset("""
a an the and or of in for to with without by is are be been being as at on per
that this those these it its their there than then not no nor but if so such
any all each other more most less least within past beyond over under from
into out up down between during after before while when where which who whom
whose do does did done has have had having will would shall should can could
may might must number count total percentage percent rate ratio time
""".split())

# Blend weights: unigrams carry the bulk of the signal, bigrams break ties
# between indicators that share vocabulary but not phrasing.
UNIGRAM_WEIGHT = 0.70
BIGRAM_WEIGHT = 0.30

# IDF for a token never seen in the corpus (e.g. free-text risk wording that
# uses a word no indicator uses). Neutral weight.
UNSEEN_IDF = 1.0


def normalise(text):
    """Lowercase, strip punctuation/stopwords, crudely singularise. Returns a list."""
    out = []
    for word in _WORD_RE.findall((text or "").lower()):
        if len(word) < 3 or word in STOPWORDS:
            continue
        # naive plural strip - "accounts"/"account" must not look different.
        # guards against "access"/"acces" and "loss"/"los".
        if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
            word = word[:-1]
        if word in STOPWORDS:
            continue
        out.append(word)
    return out


def profile(text):
    """Comparable form of one indicator's text: its unigram and bigram sets."""
    words = normalise(text)
    return {
        "uni": set(words),
        "bi": {f"{a} {b}" for a, b in zip(words, words[1:])},
    }


def build_idf(profiles):
    """Inverse document frequency over unigrams, from every profile in the corpus."""
    profiles = list(profiles)
    n = len(profiles) or 1
    df = {}
    for p in profiles:
        for token in p["uni"]:
            df[token] = df.get(token, 0) + 1
    # smoothed idf, floored at 1.0 so a token in every document still counts a little
    return {token: math.log((n + 1) / (count + 1)) + 1.0 for token, count in df.items()}


def _weighted_jaccard(a, b, idf):
    if not a or not b:
        return 0.0
    weight = lambda tokens: sum(idf.get(t, UNSEEN_IDF) for t in tokens)
    union = weight(a | b)
    return weight(a & b) / union if union else 0.0


def _plain_jaccard(a, b):
    if not a or not b:
        return 0.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def score(profile_a, profile_b, idf):
    """Blended similarity in 0.0-1.0. Not a probability - a ranking signal only."""
    return round(
        UNIGRAM_WEIGHT * _weighted_jaccard(profile_a["uni"], profile_b["uni"], idf)
        + BIGRAM_WEIGHT * _plain_jaccard(profile_a["bi"], profile_b["bi"]),
        4,
    )


def shared_terms(profile_a, profile_b, idf, limit=6):
    """The rarest tokens the two share - shown in reports so a reviewer can sanity-check
    WHY a pair was nominated, instead of trusting a bare number."""
    common = profile_a["uni"] & profile_b["uni"]
    return sorted(common, key=lambda t: -idf.get(t, UNSEEN_IDF))[:limit]
