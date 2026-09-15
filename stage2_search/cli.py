"""Simple CLI for the Stage 2 indicator search.

Usage:
  python main.py search "vendors keep having access after their contract ends"
  python main.py search SEC-IAM-33            # an existing Risk ID
  python main.py search --top 5 "..."
  python main.py search --show-weak "..."     # also list candidates that failed the bar

Related tools:
  python main.py dq       - list indicators whose id contradicts their type
  python main.py dedupe   - scan the library for near-duplicate indicators
"""
import argparse
import os
import sys

from core.llm import LLMError
from stage2_search.search import recommend_indicators

WIDTH = 82


def _row(w, index, c):
    ew = "yes" if c.get("early_warning") else "-"
    link = " *linked" if c.get("already_linked") else ""
    # "!" marks a candidate whose id segment contradicts its authoritative type
    conflict = "!" if c.get("id_prefix_conflict") else " "
    w(f"{index:>2}{conflict} {str(c.get('score')):>5}  {ew:>3}  {c['type']:<4}  "
      f"{c['indicator_id']:<14}  {c['name']}{link}\n")
    w(f"      dept: {c.get('departments') or '-'}\n")
    w(f"      -> {c.get('rationale')}\n")
    if c.get("band_reason"):
        w(f"      why not recommended: {c['band_reason']}\n")


def main():
    ap = argparse.ArgumentParser(description="Recommend candidate indicators for a risk.")
    ap.add_argument("risk", help="A Risk ID (e.g. SEC-IAM-33) or a free-text risk description")
    ap.add_argument("--top", type=int, default=10, help="max candidates (default 10)")
    ap.add_argument("--show-weak", action="store_true",
                    help="also list candidates that did not clear the quality bar")
    args = ap.parse_args()

    # A provider that is unreachable, rate limited or rejecting the key is an operational
    # condition, not a crash. Raised through, it printed a traceback ending in
    # 'LLMError: LLM HTTP 401' - which reads as a defect in this code rather than as
    # "the API key needs attention", and buries the one line that says what to do.
    try:
        res = recommend_indicators(args.risk, top_k=args.top)
    except LLMError as exc:
        sys.stdout.write(
            f"\nThe AI provider did not answer, so no shortlist was produced.\n"
            f"  {exc}\n\n"
            f"Nothing was recorded. Common causes, in order:\n"
            f"  * OPENROUTER_API_KEY is wrong, expired, or the account is out of credit\n"
            f"    (HTTP 401 or 402 above means the provider rejected the key itself)\n"
            f"  * the provider is rate limiting (HTTP 429) - wait and retry\n"
            f"  * no network route to the provider\n\n"
            f"Check it with:  python main.py doctor\n")
        return 2

    w = sys.stdout.write
    bar = res["quality_bar"]
    w("\n" + "=" * WIDTH + "\n")
    w(f"Resolved as : {res['resolved_as']}"
      + (f"  (risk_id={res['risk_id']})" if res["risk_id"] else "") + "\n")
    w(f"Quality bar : min score {bar['min_score']:g}, "
      f"within {bar['relative_drop']:g} points of the top candidate\n")
    if res["note"]:
        w(f"Note        : {res['note']}\n")
    if res["hallucinated_ids_dropped"]:
        w(f"(dropped invalid IDs from model: {res['hallucinated_ids_dropped']})\n")
    w("=" * WIDTH + "\n")

    # ---- no good match ----
    if res["no_good_match"]:
        w("\n** NO GOOD MATCH IN THE LIBRARY **\n")
        w(f"{res['no_good_match_reason']}\n")
        w(f"(abstention triggered by: {res['propose_new_source']})\n")
        w("A NEW indicator should be PROPOSED for human review. Nothing is activated.\n")
        if res["weak_candidates"]:
            w(f"\n{len(res['weak_candidates'])} candidate(s) were considered and rejected:\n")
            w("-" * WIDTH + "\n")
            for i, c in enumerate(res["weak_candidates"], 1):
                _row(w, i, c)
        return

    # ---- recommended ----
    w(f"\nRECOMMENDED ({len(res['candidates'])})\n")
    w(f"{'#':>2}  {'SCORE':>5}  {'EW':>3}  {'TYPE':<4}  {'ID':<14}  NAME\n")
    w("-" * WIDTH + "\n")
    for i, c in enumerate(res["candidates"], 1):
        _row(w, i, c)

    # ---- weak band ----
    weak = res["weak_candidates"]
    if weak:
        if args.show_weak:
            w(f"\nWEAK - FOR CONSIDERATION ONLY ({len(weak)}), not recommended\n")
            w("-" * WIDTH + "\n")
            for i, c in enumerate(weak, 1):
                _row(w, i, c)
        else:
            w(f"\n{len(weak)} weaker candidate(s) were held back by the quality bar. "
              f"Use --show-weak to see them.\n")

    # ---- overlap warning ----
    if res["overlaps"]:
        w(f"\nDUPLICATE / OVERLAP WARNINGS FOR THIS SHORTLIST ({len(res['overlaps'])})\n")
        w("-" * WIDTH + "\n")
        for o in res["overlaps"]:
            w(f"  [{o.get('verdict', 'SUSPECTED')}] {o['indicator_a']} <-> {o['indicator_b']}"
              f"   (similarity {o['similarity']:.2f}, source: {o.get('source', '-')})\n")
            w(f"    A: {o['name_a']}  [{o.get('band_a') or '?'}]\n")
            w(f"    B: {o['name_b']}  [{o.get('band_b') or '?'}]\n")
            if o.get("reason"):
                w(f"    -> {o['reason']}\n")
            w(f"    {o['note']}\n")

    # ---- footer ----
    w("\n" + "-" * WIDTH + "\n")
    w("* = already formally linked to this risk in risk_indicator_map\n")
    if any(c.get("id_prefix_conflict") for c in res["candidates"] + weak):
        w("! = this indicator's id segment contradicts its real type (data issue, not a\n"
          "    ranking error). TYPE shown above is authoritative. See: python main.py dq\n")
    w("NOTE: recommendations only. A human selects; thresholds & activation come later.\n")


if __name__ == "__main__":
    main()
