"""Near-duplicate detection over the indicator library.

The problem: indicators written by different departments say the same thing in
different words, and nothing flags it. The clearest pair in this library -

    IAM-KRI-013  Privileged SESSION  monitoring coverage gap
    SOC-KRI-014  Privileged ACTIVITY monitoring coverage gap

- is almost certainly one indicator recorded twice. If both are approved for the
same risk, the same number gets collected twice, reported twice, and disagreed
about.

Two stages, because neither extreme works on its own:

  1. NOMINATE (cheap, local). Score all pairs with textsim and keep the ones
     above a threshold. 80 indicators = 3,160 pairs; scoring them locally costs
     nothing. On its own this is not trustworthy - lexical overlap alone pairs
     "orphan accounts without owner" with "vulnerabilities without remediation
     owner", which are unrelated (textsim's IDF weighting suppresses much of
     this, but not all of it).

  2. ADJUDICATE (LLM, batched). Only nominated pairs are sent for judgement, in
     batches, with full definitions and formulas. This is where DUPLICATE vs
     OVERLAPPING vs DISTINCT is actually decided. Sending all 3,160 pairs to a
     model would be slow and expensive; sending ~40 nominees is neither.

The verdict is still a RECOMMENDATION. Nothing is merged, retired or edited -
the output is a review list for a human, consistent with the rest of the agent.

Run:  python main.py dedupe
      python main.py dedupe --threshold 0.25 --no-llm
"""
import argparse
import csv
import itertools
import os
import statistics
import sys

from core import db as dbmod
from core import textsim
from core.config import dedupe_settings
from core.llm import make_llm

_EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "exports")

# The adjudicated verdict file. search.py reads this to reuse verdicts on the live path,
# so it must only ever be written by a run that actually adjudicated.
OUT_CSV = os.path.join(_EXPORTS, "dq_indicator_duplicates.csv")

# Stage-1-only output goes somewhere else. A --no-llm run writing to OUT_CSV would
# replace real verdicts with blanks and silently downgrade every live overlap warning.
NOMINEES_CSV = os.path.join(_EXPORTS, "dq_indicator_duplicate_nominees.csv")

VERDICTS = ("DUPLICATE", "OVERLAPPING", "DISTINCT")

ADJUDICATION_SYSTEM = (
    "You are an assistant to a bank's Security & Technology Risk Management team, "
    "reviewing an indicator library for redundancy.\n\n"
    "For each numbered pair, decide whether the two indicators measure the same thing:\n"
    "  DUPLICATE   - same underlying measurement, only the wording differs. Approving "
    "both would collect the same number twice.\n"
    "  OVERLAPPING - genuinely related and partly redundant, but each captures something "
    "the other does not. Both can justifiably exist.\n"
    "  DISTINCT    - different measurements. Shared vocabulary is coincidental.\n\n"
    "Judge the MEASUREMENT (what is counted, over what population, against what basis), "
    "not the wording. Two indicators counting the same population against the same basis "
    "are duplicates even if named differently. Two indicators sharing words like 'owner', "
    "'coverage' or 'overdue' while counting different things are DISTINCT.\n\n"
    "For DUPLICATE only, name which indicator_id to keep and why (broader population, "
    "clearer definition, better data source). For anything else set keep to null.\n\n"
    "Output STRICT JSON only, no prose:\n"
    '{"verdicts": [{"pair": 1, "verdict": "DUPLICATE|OVERLAPPING|DISTINCT", '
    '"reason": "one sentence", "keep": "INDICATOR-ID or null"}]}'
)


def _text_for(row):
    """The text a duplicate would be hiding in. Name carries the most signal, so the
    definition and formula follow it rather than replacing it."""
    return " ".join(filter(None, [
        row.get("name"),
        row.get("definition"),
        row.get("formula"),
    ]))


def build_profiles(catalog):
    """Comparable profiles plus the corpus IDF they must be scored against."""
    profiles = {r["indicator_id"]: textsim.profile(_text_for(r)) for r in catalog}
    idf = textsim.build_idf(profiles.values())
    return profiles, idf


# Profiles and IDF depend only on the library's text, so rebuilding them per call is pure
# waste - and `flag_shortlist_overlaps` runs on EVERY search, tokenising all 80 indicators
# and recomputing IDF over the whole corpus just to compare five shortlisted rows.
#
# Keyed on the catalogue's content, not its identity: the key is every indicator id plus a
# hash of the text that feeds the profiles, so adding an indicator or editing a definition
# invalidates the cache by itself. A cache keyed on len(catalog) would have kept serving
# stale IDF after an edit-in-place, which is the kind of staleness nobody would think to
# look for when a duplicate stopped being flagged.
_profile_cache = {}


def _catalog_fingerprint(catalog):
    parts = [f'{r["indicator_id"]}\x1f{_text_for(r)}' for r in catalog]
    return hash("\x1e".join(sorted(parts)))


def cached_profiles(catalog):
    """`build_profiles`, memoised on the catalogue's contents."""
    key = _catalog_fingerprint(catalog)
    cached = _profile_cache.get(key)
    if cached is None:
        cached = build_profiles(catalog)
        # one entry: the catalogue rarely changes within a process, and holding old
        # generations would keep whole tokenised libraries alive for nothing
        _profile_cache.clear()
        _profile_cache[key] = cached
    return cached


def _distribution(scores):
    """Where the threshold sits in the actual score distribution.

    IDF is relative to the library, so absolute thresholds drift as the library grows.
    Reporting the distribution alongside every scan makes that drift visible instead of
    leaving a stale threshold silently nominating nothing.
    """
    if not scores:
        return {}
    ordered = sorted(scores)
    pick = lambda q: ordered[min(len(ordered) - 1, int(q * len(ordered)))]
    return {
        "median": round(statistics.median(ordered), 4),
        "p95": round(pick(0.95), 4),
        "p99": round(pick(0.99), 4),
        "max": round(ordered[-1], 4),
    }


def nominate(catalog, threshold, profiles=None, idf=None, max_pairs=None):
    """Stage 1: pairs above `threshold`, most similar first.

    Same unit and same measurement frequency are recorded as corroborating signals -
    two indicators measuring the same thing usually agree on both - but they do not
    change the score. They are context for the adjudicator and the reviewer.

    Returns (nominees, distribution, dropped) where `dropped` counts pairs that passed
    the threshold but fell outside max_pairs. Reported, never silently discarded.
    """
    if profiles is None or idf is None:
        profiles, idf = cached_profiles(catalog)
    if max_pairs is None:
        max_pairs = dedupe_settings().max_pairs
    by_id = {r["indicator_id"]: r for r in catalog}

    nominees = []
    all_scores = []
    for a, b in itertools.combinations(sorted(by_id), 2):
        sim = textsim.score(profiles[a], profiles[b], idf)
        all_scores.append(sim)
        if sim < threshold:
            continue
        ra, rb = by_id[a], by_id[b]
        nominees.append({
            "indicator_a": a,
            "indicator_b": b,
            "similarity": sim,
            "shared_terms": ", ".join(textsim.shared_terms(profiles[a], profiles[b], idf)),
            "name_a": ra["name"],
            "name_b": rb["name"],
            "type_a": ra["indicator_type"],
            "type_b": rb["indicator_type"],
            "same_type": ra["indicator_type"] == rb["indicator_type"],
            "same_unit": bool(ra.get("unit")) and ra.get("unit") == rb.get("unit"),
            "same_frequency": (bool(ra.get("frequency"))
                               and ra.get("frequency") == rb.get("frequency")),
            "cross_department": _cross_department(ra.get("departments"), rb.get("departments")),
        })
    nominees.sort(key=lambda p: -p["similarity"])
    dropped = max(0, len(nominees) - max_pairs)
    return nominees[:max_pairs], _distribution(all_scores), dropped


def _cross_department(dept_a, dept_b):
    """True when the two indicators share no department - the case where the same
    measurement was most likely written twice by teams unaware of each other."""
    split = lambda d: {x.strip() for x in (d or "").split(";") if x.strip()}
    sa, sb = split(dept_a), split(dept_b)
    return bool(sa and sb and not (sa & sb))


def _pair_block(index, pair, by_id):
    """One pair rendered for the adjudicator, with the detail the verdict depends on."""
    lines = [f"PAIR {index}"]
    for side in ("a", "b"):
        row = by_id[pair[f"indicator_{side}"]]
        lines.append(
            f'  {side.upper()}: {row["indicator_id"]} [{row["indicator_type"]}] {row["name"]}\n'
            f'     definition: {(row.get("definition") or "-").strip()}\n'
            f'     formula   : {(row.get("formula") or "-").strip()}\n'
            f'     unit/freq : {row.get("unit") or "-"} / {row.get("frequency") or "-"}\n'
            f'     dept      : {row.get("departments") or "-"}'
        )
    lines.append(f'  lexical similarity: {pair["similarity"]} '
                 f'(shared distinctive terms: {pair["shared_terms"] or "-"})')
    return "\n".join(lines)


def adjudicate(nominees, catalog, llm=None, batch_size=None):
    """Stage 2: LLM verdict on nominated pairs only. Returns nominees with verdicts attached.

    Batched to bound cost. A batch that fails to parse marks its pairs UNRESOLVED rather
    than failing the whole scan - a partial report is useful, a lost one is not.
    """
    if not nominees:
        return []
    llm = llm or make_llm()
    batch_size = batch_size or dedupe_settings().batch_size
    by_id = {r["indicator_id"]: r for r in catalog}
    out = []

    for start in range(0, len(nominees), batch_size):
        batch = nominees[start:start + batch_size]
        blocks = [_pair_block(i, p, by_id) for i, p in enumerate(batch, 1)]
        prompt = (
            f"Judge these {len(batch)} candidate pairs from the indicator library.\n\n"
            + "\n\n".join(blocks)
            + f"\n\nReturn exactly {len(batch)} verdicts, one per pair, as strict JSON."
        )
        sys.stdout.write(f"  adjudicating pairs {start + 1}-{start + len(batch)} "
                         f"of {len(nominees)}...\n")
        try:
            parsed, _ = llm.chat_json(ADJUDICATION_SYSTEM, prompt, max_tokens=2000)
            verdicts = {v.get("pair"): v for v in parsed.get("verdicts", [])}
        except Exception as exc:                      # noqa: BLE001 - see docstring
            sys.stdout.write(f"    ! batch failed ({type(exc).__name__}); marked UNRESOLVED\n")
            verdicts = {}

        for i, pair in enumerate(batch, 1):
            verdict = verdicts.get(i) or {}
            raw = str(verdict.get("verdict", "")).strip().upper()
            pair = dict(pair)
            pair["verdict"] = raw if raw in VERDICTS else "UNRESOLVED"
            pair["reason"] = verdict.get("reason") or ""
            keep = verdict.get("keep")
            # only trust a keep-id that is real and actually in this pair
            pair["keep"] = keep if keep in (pair["indicator_a"], pair["indicator_b"]) else ""
            out.append(pair)
    return out


def scan(conn=None, threshold=None, use_llm=True, llm=None):
    """Full library scan. Returns (rows, stats)."""
    settings = dedupe_settings()
    threshold = settings.nominate_threshold if threshold is None else threshold
    own_conn = conn is None
    conn = conn or dbmod.connect()
    try:
        catalog = dbmod.get_indicator_catalog(conn)
    finally:
        if own_conn:
            conn.close()

    total_pairs = len(catalog) * (len(catalog) - 1) // 2
    nominees, distribution, dropped = nominate(catalog, threshold)
    rows = adjudicate(nominees, catalog, llm=llm) if use_llm else nominees

    counts = {}
    for r in rows:
        key = r.get("verdict", "NOT ADJUDICATED")
        counts[key] = counts.get(key, 0) + 1
    stats = {
        "indicators": len(catalog),
        "pairs_possible": total_pairs,
        "pairs_nominated": len(nominees),
        "pairs_dropped_by_cap": dropped,
        "threshold": threshold,
        "distribution": distribution,
        "adjudicated": use_llm,
        "verdicts": counts,
    }
    return rows, stats


def load_scan_verdicts(path=OUT_CSV):
    """Adjudicated verdicts from the last full scan(), keyed by sorted id pair.

    Lets the live search path reuse judgements already paid for, instead of re-deriving
    a weaker answer from wording alone. Missing/unreadable file is not an error - the
    caller falls back to lexical scoring.
    """
    path = os.path.abspath(path)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            return {
                tuple(sorted((r["indicator_a"], r["indicator_b"]))): {
                    "verdict": r.get("verdict", ""),
                    "reason": r.get("reason", ""),
                    "keep": r.get("keep", ""),
                }
                for r in csv.DictReader(fh)
                # a blank verdict carries no judgement; skipping it makes the caller
                # fall back to lexical rather than treat "unjudged" as "cleared"
                if r.get("indicator_a") and r.get("indicator_b")
                and (r.get("verdict") or "").strip().upper() in VERDICTS
            }
    except (OSError, csv.Error):
        return {}


def flag_shortlist_overlaps(candidate_ids, catalog, threshold=None, bands=None,
                            verdicts=None):
    """Overlap check inside one search shortlist. No LLM call - must stay fast and free.

    Two sources, in priority order:

      1. VERDICTS from the last full scan(), when one has been run. These are already
         adjudicated, so they are both more accurate and cheaper than re-scoring:
         a confirmed DUPLICATE is reported however its wording happens to score, and a
         confirmed DISTINCT is suppressed instead of being raised as a false alarm.
      2. LEXICAL fallback for pairs the scan has not covered, using the same nomination
         threshold as the scan. The live bar must never be STRICTER than the scan's, or
         a pair the scan calls a duplicate can fall below the live warning - which is
         exactly what happened to IAM-KRI-007/IAM-RAI-017 (DUPLICATE, similarity 0.264)
         against an earlier live bar of 0.28.

    `candidate_ids` should span the WHOLE shortlist, weak candidates included: a duplicate
    pair split across the recommended/weak boundary is still a duplicate, and a reviewer
    reading the weak band may promote one of them. `bands` optionally maps id -> band name
    so the warning can say where each side landed.
    """
    settings = dedupe_settings()
    threshold = settings.nominate_threshold if threshold is None else threshold
    bands = bands or {}
    verdicts = load_scan_verdicts() if verdicts is None else verdicts
    ids = [i for i in candidate_ids if i]
    if len(ids) < 2:
        return []

    # IDF must come from the whole library, not from the 5 shortlisted rows, or every
    # term looks rare and everything looks similar. Cached, because this runs on every
    # search and the library's text does not change between them.
    profiles, idf = cached_profiles(catalog)
    by_id = {r["indicator_id"]: r for r in catalog}

    pairs = []
    for a, b in itertools.combinations(sorted(set(ids)), 2):
        if a not in profiles or b not in profiles:
            continue
        sim = textsim.score(profiles[a], profiles[b], idf)
        judged = verdicts.get((a, b)) or {}
        verdict = (judged.get("verdict") or "").upper()

        if verdict in ("DUPLICATE", "OVERLAPPING"):
            note = (f"{verdict} per the last library scan"
                    + (f" - recommend keeping {judged['keep']}" if judged.get("keep") else "")
                    + ". Do not approve both without resolving this.")
            source = "adjudicated scan"
        elif verdict == "DISTINCT":
            continue                     # already cleared by adjudication - not a warning
        elif sim >= threshold:
            verdict = "SUSPECTED"
            note = ("Suspected overlap on wording, not yet adjudicated - run "
                    "'python main.py dedupe' to confirm before approving both.")
            source = "lexical"
        else:
            continue

        pairs.append({
            "indicator_a": a,
            "indicator_b": b,
            "band_a": bands.get(a),
            "band_b": bands.get(b),
            "verdict": verdict,
            "source": source,
            "similarity": sim,
            "name_a": by_id[a]["name"],
            "name_b": by_id[b]["name"],
            "shared_terms": ", ".join(textsim.shared_terms(profiles[a], profiles[b], idf)),
            "reason": judged.get("reason", ""),
            "note": note,
        })

    # confirmed findings first, then by similarity
    rank = {"DUPLICATE": 0, "OVERLAPPING": 1, "SUSPECTED": 2}
    pairs.sort(key=lambda p: (rank.get(p["verdict"], 3), -p["similarity"]))
    return pairs


def write_csv(rows, path=OUT_CSV):
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cols = ["verdict", "similarity", "indicator_a", "name_a", "type_a",
            "indicator_b", "name_b", "type_b", "keep", "reason",
            "shared_terms", "same_type", "same_unit", "same_frequency", "cross_department"]
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow({c: r.get(c, "") for c in cols})
    return path


def main():
    ap = argparse.ArgumentParser(description="Find near-duplicate indicators in the library.")
    ap.add_argument("--threshold", type=float, default=None,
                    help="lexical nomination threshold 0-1 (default from config)")
    ap.add_argument("--no-llm", action="store_true",
                    help="stage 1 only: nominate pairs, skip LLM adjudication")
    args = ap.parse_args()

    rows, stats = scan(threshold=args.threshold, use_llm=not args.no_llm)

    w = sys.stdout.write
    w("\n" + "=" * 88 + "\n")
    w("INDICATOR LIBRARY - NEAR-DUPLICATE SCAN\n")
    w("=" * 88 + "\n")
    w(f'Indicators            : {stats["indicators"]}\n')
    w(f'Pairs possible        : {stats["pairs_possible"]}\n')
    w(f'Pairs nominated       : {stats["pairs_nominated"]}  '
      f'(similarity >= {stats["threshold"]})\n')
    dist = stats.get("distribution") or {}
    if dist:
        w(f'Score distribution    : median {dist["median"]}, p95 {dist["p95"]}, '
          f'p99 {dist["p99"]}, max {dist["max"]}\n')
        w(f'                        (threshold {stats["threshold"]} sits '
          f'{"above" if stats["threshold"] >= dist["p99"] else "below"} p99 - '
          f'these are IDF-weighted scores, not percentages)\n')
    if stats.get("pairs_dropped_by_cap"):
        w(f'!! {stats["pairs_dropped_by_cap"]} further pair(s) passed the threshold but were\n'
          f'   NOT judged, capped by DEDUPE_MAX_PAIRS. Raise the cap or the threshold.\n')
    w(f'LLM adjudication      : {"yes" if stats["adjudicated"] else "no (stage 1 only)"}\n')
    for verdict, count in sorted(stats["verdicts"].items(), key=lambda kv: -kv[1]):
        w(f'    {verdict:<14} {count}\n')
    w("-" * 88 + "\n")

    for r in rows:
        head = f'{r.get("verdict", "NOMINATED"):<12} sim {r["similarity"]:.3f}'
        flags = [k for k in ("same_type", "same_unit", "same_frequency", "cross_department")
                 if r.get(k)]
        w(f'\n{head}   {r["indicator_a"]} [{r["type_a"]}]  <->  '
          f'{r["indicator_b"]} [{r["type_b"]}]\n')
        w(f'    A: {r["name_a"]}\n')
        w(f'    B: {r["name_b"]}\n')
        if r.get("reason"):
            w(f'    -> {r["reason"]}\n')
        if r.get("keep"):
            w(f'    -> recommend keeping {r["keep"]}\n')
        if flags:
            w(f'    signals: {", ".join(flags)}\n')

    path = write_csv(rows, OUT_CSV if stats["adjudicated"] else NOMINEES_CSV)
    w(f"\nSaved: {path}\n")
    if not stats["adjudicated"]:
        w(f"Stage 1 only - no verdicts, so this did NOT touch "
          f"{os.path.basename(OUT_CSV)} (which live searches read).\n")
    w("RECOMMENDATIONS ONLY - nothing merged, retired or edited. A human decides.\n")


if __name__ == "__main__":
    main()
