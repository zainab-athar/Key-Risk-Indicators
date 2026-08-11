"""Run example risks through the Stage 2 agent and write a presentable Excel report.

Four sheets:
  Results        ranked candidates per example, split into RECOMMENDED and WEAK by the
                 quality bar, including one risk the library deliberately cannot serve.
  Summary        one line per example.
  Data Quality   every indicator whose id segment contradicts its authoritative type.
  Duplicates     adjudicated near-duplicate pairs found in the library.
"""
import os
import sys

import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side

from core import db as dbmod
from stage2_search import dedupe
from stage2_search import dq
from core.config import ranking_settings
from core.llm import make_llm
from stage2_search.search import recommend_indicators

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                   "Stage2_Search_Demo_2026-08-04.xlsx")

EXAMPLES = [
    ("Third-party access not removed", "vendors keep having access to our systems after their contract ends"),
    ("Role-change access creep", "staff who change roles keep their old access"),
    ("Blind spots in monitoring", "we are not detecting attacks in our cloud logs"),
    ("Unpatched critical vulnerabilities", "critical known vulnerabilities are left unpatched for too long"),
    ("Existing library risk (by ID)", "SEC-IAM-33"),
    # Deliberately outside the library's coverage. The library is 80 technology and
    # security indicators; it holds nothing on conduct. The correct answer is to
    # abstain and propose a new indicator - so this example exercises the abstention
    # path, which every other example leaves untested.
    ("Out of coverage - conduct risk (expect NO MATCH)",
     "relationship managers may be mis-selling investment products to retail customers "
     "in order to hit quarterly sales targets"),
]
TOP_K = 5

# ---- styles: shared with the implementation workbook so both look like one document ----
from reports.styles import (AMBER, BORDER as border, BOLD as bold, CENTER as center,
                            GREEN, GREY, LIGHT, NAVY, RED, WHITE_BOLD as white_bold,
                            WRAP as wrap, fill as hfill, save as _save)


def _header_row(ws, row, headers, widths=None):
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font = white_bold
        cell.fill = hfill(NAVY)
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        cell.border = border
    if widths:
        for i, wdt in enumerate(widths, 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = wdt


def _title(ws, span, text, size=14):
    ws.merge_cells(span)
    first = span.split(":")[0]
    ws[first] = text
    ws[first].font = Font(bold=True, size=size, color="FFFFFF")
    ws[first].fill = hfill(NAVY)
    ws[first].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[int("".join(ch for ch in first if ch.isdigit()))].height = 26


def _note(ws, span, text, height=30):
    ws.merge_cells(span)
    first = span.split(":")[0]
    ws[first] = text
    ws[first].font = Font(italic=True, size=9)
    ws[first].alignment = wrap
    ws.row_dimensions[int("".join(ch for ch in first if ch.isdigit()))].height = height


# ============================ Sheet 1: Results ============================
def sheet_results(wb, runs, model, bar):
    ws = wb.active
    ws.title = "Results"

    _title(ws, "A1:M1", "AI Agent - Stage 2: Indicator Identification - Demonstration Results")
    _note(ws, "A2:M2",
          "Principle: AI RECOMMENDS - a human REVIEWS and APPROVES. The agent ranks candidates "
          "from the existing 80-indicator library; it does not invent indicators or set thresholds. "
          f"Model: {model}. "
          f"Quality bar: a candidate is RECOMMENDED only if it scores at least {bar['min_score']:g} "
          f"AND is within {bar['relative_drop']:g} points of the top candidate; everything else is "
          "banded WEAK and shown separately. When nothing clears the bar the agent abstains "
          "(see Example 6). " + dq.TYPE_AUTHORITY_NOTE, height=54)

    headers = ["Ex.", "Risk Input", "Input Type", "Band", "Rank", "Score (0-100)",
               "Early Warning", "Indicator ID", "Type (authoritative)", "ID/Type conflict",
               "Indicator Name", "Department(s)", "Why recommended / why held back"]
    hr = 3
    _header_row(ws, hr, headers,
                widths=[5, 32, 13, 13, 6, 11, 10, 15, 11, 11, 32, 28, 52])

    r = hr + 1
    for ex_num, (title, risk, res) in enumerate(runs, 1):
        input_type = "Existing Risk ID" if res["resolved_as"] == "existing_risk" else "Free text"
        input_label = risk + (f"\n(resolved: {res['risk_id']})" if res["risk_id"] else "")
        block_start = r
        band_colour = GREY if ex_num % 2 == 0 else "FFFFFF"

        if res["no_good_match"]:
            cell = ws.cell(row=r, column=4, value="NO MATCH")
            cell.font = bold
            cell.fill = hfill(RED)
            cell.alignment = center
            ws.cell(row=r, column=11,
                    value="No indicator in the library fits this risk - a NEW indicator "
                          "should be PROPOSED for human review. Nothing activated.").alignment = wrap
            ws.cell(row=r, column=13, value=res["no_good_match_reason"]).alignment = wrap
            r += 1

        for band_label, items, colour in (("RECOMMENDED", res["candidates"], GREEN),
                                          ("WEAK - not recommended", res["weak_candidates"], AMBER)):
            for rank, c in enumerate(items, 1):
                bcell = ws.cell(row=r, column=4, value=band_label)
                bcell.fill = hfill(colour)
                bcell.alignment = center
                ws.cell(row=r, column=5, value=rank).alignment = center
                ws.cell(row=r, column=6, value=c.get("score")).alignment = center
                ws.cell(row=r, column=7, value=("Yes" if c.get("early_warning") else "-")).alignment = center
                ws.cell(row=r, column=8, value=c["indicator_id"])
                ws.cell(row=r, column=9, value=c["type"]).alignment = center
                conflict = ws.cell(
                    row=r, column=10,
                    value=(f'YES - id says {c["id_segment_implies"]}'
                           if c.get("id_prefix_conflict") else "-"))
                conflict.alignment = center
                if c.get("id_prefix_conflict"):
                    conflict.fill = hfill(AMBER)
                ws.cell(row=r, column=11, value=c["name"]).alignment = wrap
                ws.cell(row=r, column=12, value=c.get("departments")).alignment = wrap
                reason = c.get("rationale") or ""
                if c.get("band_reason"):
                    reason += f'\n[HELD BACK: {c["band_reason"]}]'
                ws.cell(row=r, column=13, value=reason).alignment = wrap
                r += 1

        # overlap warnings for this example, as their own flagged rows
        for o in res.get("overlaps", []):
            cell = ws.cell(row=r, column=4, value="OVERLAP WARNING")
            cell.fill = hfill(AMBER)
            cell.alignment = center
            ws.cell(row=r, column=11,
                    value=f'{o["indicator_a"]} ({o.get("band_a") or "?"}) and '
                          f'{o["indicator_b"]} ({o.get("band_b") or "?"}) look like the '
                          f'same indicator reworded').alignment = wrap
            ws.cell(row=r, column=13,
                    value=f'{o["note"]} (similarity {o["similarity"]:.2f}; '
                          f'shared terms: {o["shared_terms"]})').alignment = wrap
            r += 1

        end = max(r - 1, block_start)
        for col in (1, 2, 3):
            ws.merge_cells(start_row=block_start, start_column=col, end_row=end, end_column=col)
        ws.cell(row=block_start, column=1, value=ex_num).alignment = center
        ws.cell(row=block_start, column=1).font = bold
        ws.cell(row=block_start, column=2, value=input_label).alignment = wrap
        ws.cell(row=block_start, column=2).font = bold
        ws.cell(row=block_start, column=3, value=input_type).alignment = center

        for rr in range(block_start, end + 1):
            for cc in range(1, 14):
                cell = ws.cell(row=rr, column=cc)
                cell.border = border
                if cell.fill.fgColor.rgb in (None, "00000000"):
                    cell.fill = hfill(band_colour)

    ws.freeze_panes = "A4"


# ============================ Sheet 2: Summary ============================
def sheet_summary(wb, runs):
    ws = wb.create_sheet("Summary")
    _title(ws, "A1:G1", "Stage 2 Demonstration - Summary", size=13)
    _header_row(ws, 2,
                ["Ex.", "Scenario", "Risk Input", "Recommended", "Held back (weak)",
                 "Overlap warnings", "Top Recommendation"],
                widths=[5, 30, 32, 13, 15, 14, 46])
    for i, (title, risk, res) in enumerate(runs, 1):
        top = res["candidates"][0] if res["candidates"] else None
        if top:
            topstr = f'{top["indicator_id"]} - {top["name"]} (score {top["score"]})'
        else:
            topstr = "NO MATCH - agent abstained, proposes a NEW indicator"
        row = [i, title, risk, len(res["candidates"]), len(res["weak_candidates"]),
               len(res.get("overlaps", [])), topstr]
        for c, v in enumerate(row, 1):
            cell = ws.cell(row=2 + i, column=c, value=v)
            cell.alignment = wrap if c in (2, 3, 7) else center
            cell.border = border
            if c == 7 and not top:
                cell.fill = hfill(RED)
    ws.freeze_panes = "A3"


# ==================== Sheet 3: Data Quality (item 1) ====================
def sheet_data_quality(wb, conflicts, total):
    ws = wb.create_sheet("Data Quality - ID vs Type")
    _title(ws, "A1:F1", "Data Quality - indicator id segment vs authoritative type", size=13)
    stats = dq.summarise(conflicts, total)
    _note(ws, "A2:F2",
          dq.TYPE_AUTHORITY_NOTE
          + f' Checked {stats["indicators_total"]} indicators: {stats["conflicts"]} conflict, '
            f'{stats["clean"]} do not. The agent has always read the column, so its rankings '
            "were never affected by this - but a reader comparing the id with the type sees a "
            "contradiction, which is why every conflict is listed here. NO IDS HAVE BEEN "
            "CHANGED: they are referenced by risk_indicator_map, indicator_control, "
            "threshold_rule and circulated documents, so renaming is a separate planned "
            "change for which this list is the input.", height=68)
    _header_row(ws, 3,
                ["Indicator ID", "ID segment implies", "Authoritative type",
                 "Indicator Name", "Department(s)", "Resolution"],
                widths=[16, 18, 17, 40, 30, 46])
    for i, c in enumerate(conflicts, 1):
        row = [c["indicator_id"], c["id_segment_implies"], c["authoritative_type"],
               c["name"], c["departments"], c["resolution"]]
        for col, v in enumerate(row, 1):
            cell = ws.cell(row=3 + i, column=col, value=v)
            cell.alignment = center if col in (2, 3) else wrap
            cell.border = border
            if col == 2:
                cell.fill = hfill(AMBER)
            elif col == 3:
                cell.fill = hfill(GREEN)
    ws.freeze_panes = "A4"


# ==================== Sheet 4: Duplicates (item 5) ====================
def sheet_duplicates(wb, rows, stats):
    ws = wb.create_sheet("Duplicate Scan")
    _title(ws, "A1:J1", "Indicator Library - Near-Duplicate Scan", size=13)
    dist = stats.get("distribution") or {}
    verdicts = ", ".join(f"{k} {v}" for k, v in
                         sorted(stats["verdicts"].items(), key=lambda kv: -kv[1]))
    _note(ws, "A2:J2",
          f'Two stages. (1) All {stats["pairs_possible"]} possible pairs of '
          f'{stats["indicators"]} indicators were scored locally on wording; '
          f'{stats["pairs_nominated"]} scored at or above {stats["threshold"]} and were '
          f'nominated. (2) Only those nominees were sent to the model for judgement, which '
          f'is what separates a real duplicate from two indicators that merely share '
          f'vocabulary. Verdicts: {verdicts}. '
          + (f'Score distribution: median {dist.get("median")}, p95 {dist.get("p95")}, '
             f'p99 {dist.get("p99")}, max {dist.get("max")} - these are IDF-weighted '
             "similarity scores, not percentages. " if dist else "")
          + "DUPLICATE = same measurement, wording differs. OVERLAPPING = partly redundant, "
            "both can justifiably exist. DISTINCT = unrelated; shared words were coincidental. "
            "RECOMMENDATIONS ONLY - nothing has been merged, retired or edited.", height=76)
    _header_row(ws, 3,
                ["Verdict", "Similarity", "Indicator A", "Name A", "Type A",
                 "Indicator B", "Name B", "Type B", "Recommend keeping", "Reason"],
                widths=[13, 11, 15, 34, 8, 15, 34, 8, 17, 56])
    colours = {"DUPLICATE": RED, "OVERLAPPING": AMBER, "DISTINCT": GREEN}
    for i, r in enumerate(rows, 1):
        verdict = r.get("verdict", "NOMINATED")
        row = [verdict, r.get("similarity"), r["indicator_a"], r["name_a"], r.get("type_a"),
               r["indicator_b"], r["name_b"], r.get("type_b"),
               r.get("keep") or "-", r.get("reason") or ""]
        for col, v in enumerate(row, 1):
            cell = ws.cell(row=3 + i, column=col, value=v)
            cell.alignment = wrap if col in (4, 7, 10) else center
            cell.border = border
            if col == 1:
                cell.fill = hfill(colours.get(verdict, GREY))
                cell.font = bold
    ws.freeze_panes = "A4"


def build():
    conn = dbmod.connect()
    llm = make_llm()
    bar = vars(ranking_settings())

    runs = []
    for title, risk in EXAMPLES:
        sys.stdout.write(f"running: {risk[:60]}...\n")
        res = recommend_indicators(risk, top_k=TOP_K, llm=llm, conn=conn)
        runs.append((title, risk, res))

    sys.stdout.write("checking id/type conflicts...\n")
    catalog = dbmod.get_indicator_catalog(conn)
    conflicts = dq.find_type_conflicts(conn)

    sys.stdout.write("scanning for near-duplicate indicators...\n")
    dup_rows, dup_stats = dedupe.scan(conn=conn, llm=llm)
    conn.close()

    wb = openpyxl.Workbook()
    sheet_results(wb, runs, llm.s.model, bar)
    sheet_summary(wb, runs)
    sheet_data_quality(wb, conflicts, len(catalog))
    sheet_duplicates(wb, dup_rows, dup_stats)

    sys.stdout.write(f"\nSaved: {_save(wb, OUT)}\n")


if __name__ == "__main__":
    build()
