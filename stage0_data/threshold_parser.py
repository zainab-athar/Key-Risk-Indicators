"""Parse the free-text Green/Amber/Red threshold string into structured rules.

Design stance (matches the project principle "Rules calculate ... Humans approve"):
  * NEVER invent a number. If a band/condition can't be parsed cleanly, emit a row
    with parse_confidence='low' and the raw text, so a human reviews it (steps.json 1.4).
  * Anchor on numbers, do NOT split on 'and'/'or' -- because ' or ' appears INSIDE
    metric names ("critical or privileged orphan accounts"). Splitting there is wrong.

Returns a list of dicts, one per condition, ready to insert into threshold_rule:
  band, condition_seq, metric_label, operator, value_low, value_high, unit,
  join_to_next, parse_confidence, raw_fragment
"""
import re

BANDS = ("green", "amber", "red")

# A numeric anchor: optional comparator, a number, optional percent sign.
_ANCHOR = re.compile(r"(≤|≥|<=|>=|<|>)?\s*(\d+(?:\.\d+)?)\s*(%)?")

# Words that signal a qualitative clause we should NOT trust as a clean numeric threshold.
_QUALITATIVE = (
    "any ", "past review", "compensating", "no legitimate",
    "immediate removal", "approved exception", "with evidence",
)

_OP_MAP = {"≤": "<=", "≥": ">=", "<=": "<=", ">=": ">=", "<": "<", ">": ">"}


def _detect_unit(text):
    t = text.lower()
    if "%" in text:
        return "percent"
    if "business day" in t or re.search(r"\bday", t):
        return "days"
    if re.search(r"\bhour", t):
        return "hours"
    return "count"


def _normalise_words(band_text):
    # spelled-out small numbers used as thresholds
    band_text = re.sub(r"\bOne\b", "1", band_text)
    band_text = re.sub(r"\bZero\b", "0", band_text)
    return band_text


def _is_qualitative(text):
    t = text.lower()
    return any(k in t for k in _QUALITATIVE)


def parse_band(band_name, band_text):
    """Parse a single band's text into >=1 condition dicts."""
    raw = band_text.strip()
    text = _normalise_words(raw)
    anchors = list(_ANCHOR.finditer(text))

    # No number anywhere -> one qualitative, low-confidence rule holding the raw text.
    if not anchors:
        return [dict(
            band=band_name, condition_seq=1, metric_label=raw or None,
            operator=None, value_low=None, value_high=None, unit=None,
            join_to_next=None, parse_confidence="low", raw_fragment=raw,
        )]

    # Merge "A to B" range pairs (e.g. "95% to <99%", "1 to 3") into single conditions.
    merged = []  # list of (op, low, high, start, end)
    i = 0
    while i < len(anchors):
        a = anchors[i]
        op = _OP_MAP.get(a.group(1)) if a.group(1) else None
        val = float(a.group(2))
        # look ahead: is the gap to the next anchor just a 'to' range connector?
        if i + 1 < len(anchors):
            gap = text[a.end():anchors[i + 1].start()]
            if re.fullmatch(r"\s*%?\s*to\s*", gap, flags=re.I):
                b = anchors[i + 1]
                high = float(b.group(2))
                merged.append(("between", val, high, a.start(), b.end()))
                i += 2
                continue
        merged.append((op or "=", val, None, a.start(), a.end()))
        i += 1

    conditions = []
    for idx, (op, low, high, start, end) in enumerate(merged):
        # label = text from this condition's number to the next condition's number,
        # plus (for the first) any prefix text before the first number.
        next_start = merged[idx + 1][3] if idx + 1 < len(merged) else len(text)
        label_region = text[end:next_start]
        prefix = text[:start] if idx == 0 else ""
        label_full = (prefix + " " + label_region).strip(" ,;")

        # connective to the NEXT condition = last and/or in the gap before next number
        join_to_next = None
        if idx + 1 < len(merged):
            gap_text = text[end:next_start]
            m = None
            for mm in re.finditer(r"\b(and|or)\b", gap_text, flags=re.I):
                m = mm  # keep last -> closest to next number
            if m:
                join_to_next = m.group(1).upper()

        unit_region = text[start:next_start]
        unit = _detect_unit(unit_region)

        # metric_label: strip the leading operator/number/% and trailing connective word
        label = re.sub(r"^\s*(≤|≥|<=|>=|<|>)?\s*\d+(?:\.\d+)?\s*%?\s*", "", label_region).strip(" ,;")
        if not label:
            label = label_full
        label = re.sub(r"\b(and|or)\s*$", "", label, flags=re.I).strip(" ,;")

        confidence = "high"
        if _is_qualitative(label_full) or op is None:
            confidence = "low"

        conditions.append(dict(
            band=band_name,
            condition_seq=idx + 1,
            metric_label=label or None,
            operator=op,
            value_low=low,
            value_high=high,
            unit=unit,
            join_to_next=join_to_next,
            parse_confidence=confidence,
            raw_fragment=raw,
        ))
    return conditions


def parse_threshold(threshold_text):
    """Parse a full 'Green: ... | Amber: ... | Red: ...' string into condition rows."""
    if not threshold_text or not str(threshold_text).strip():
        return []
    rows = []
    # split into bands on the pipe; tolerate missing labels
    segments = str(threshold_text).split("|")
    for seg in segments:
        seg = seg.strip()
        if not seg:
            continue
        m = re.match(r"(green|amber|red)\s*[:\-]\s*(.*)", seg, flags=re.I | re.S)
        if not m:
            # a band segment we couldn't label -> low-confidence catch-all
            rows.append(dict(
                band=None, condition_seq=1, metric_label=seg, operator=None,
                value_low=None, value_high=None, unit=None, join_to_next=None,
                parse_confidence="low", raw_fragment=seg,
            ))
            continue
        band = m.group(1).lower()
        rows.extend(parse_band(band, m.group(2)))
    return rows


if __name__ == "__main__":
    # quick self-test against tricky real examples
    tests = [
        "Green: 0 active leaver accounts beyond SLA | Amber: 1 active leaver account beyond SLA or ≤1% non-critical breach | Red: >1 active leaver account beyond SLA or any privileged leaver access",
        "Green: 0 critical or privileged orphan accounts and ≤1% total orphan accounts | Amber: 1 critical or privileged orphan account or >1% to 3% total orphan accounts | Red: >1 critical/privileged orphan account or >3% total orphan accounts",
        "Green: ≥99% total coverage and 100% privileged/remote coverage | Amber: 95% to <99% total coverage or any approved exception past review date | Red: <95% total coverage",
        "Green: 100% reviewed and reset within SLA | Amber: One non-critical review breach with compensating evidence | Red: >1 breach or any privileged/high-risk breach",
        "Green: 0 high-risk entitlements without owner | Amber: 1 to 3 high-risk entitlements without owner | Red: >3 high-risk entitlements without owner",
    ]
    import sys
    for t in tests:
        sys.stdout.write("\n=== " + t[:70] + " ...\n")
        for r in parse_threshold(t):
            sys.stdout.write(
                f"  [{r['band']}] #{r['condition_seq']} op={r['operator']} "
                f"lo={r['value_low']} hi={r['value_high']} unit={r['unit']} "
                f"join={r['join_to_next']} conf={r['parse_confidence']} "
                f"label={r['metric_label']!r}\n"
            )
