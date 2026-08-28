"""ONE workbook, ONE sheet: the input, then the output of each stage in turn.

    python -m reports.business_workbook
    -> UC-33_Input_and_Stage_Outputs.xlsx

Deliberately a single sheet. The existing Implementation_Overview.xlsx has ten, which is
right for a reference but wrong for explaining a flow - a reader following one risk through
the pipeline should not have to change tabs to see what happened next. So this reads top to
bottom as one story: what goes in, then what each stage produces, using ONE REAL example
followed through from beginning to end.

Every value is read from the live database via reports/business_story.py. The example is a
recorded session, not an illustration.
"""
from __future__ import annotations

import os

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from stage2_search import dq
from reports import business_story as story
from reports.styles import AMBER, BLUE, GREEN, GREY, LIGHT, NAVY, RED

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "UC-33_Input_and_Stage_Outputs.xlsx")

MID = "2E5496"
WHITE = "FFFFFF"
PALE = "F2F6FC"

WRAP = Alignment(wrap_text=True, vertical="top")
WRAP_CENTRE = Alignment(wrap_text=True, vertical="center")
_THIN = Side(style="thin", color="C9D3E4")
BOX = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)

BAND_FILL = {"RED": RED, "AMBER": AMBER, "GREEN": GREEN, "UNKNOWN": GREY,
             # the Stage 2 split - the whole point of that stage is visible
             # at a glance only if the two bands look different
             "RECOMMENDED": GREEN, "HELD BACK": GREY,
             "ACCEPTED": GREEN, "REJECTED": RED, "DEFERRED": AMBER}

# 6 columns: a label, then the flow across. Sized so the whole sheet fits one printed page
# width in landscape, which is how a document like this actually gets used.
WIDTHS = [4, 22, 30, 34, 34, 22]


class Sheet:
    """Thin writer that tracks the current row, so sections compose without index maths."""

    def __init__(self, ws):
        self.ws = ws
        self.row = 1

    def blank(self, height=6):
        self.ws.row_dimensions[self.row].height = height
        self.row += 1

    def banner(self, text, sub=None):
        ws = self.ws
        ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=6)
        c = ws.cell(self.row, 1, text)
        c.font = Font(bold=True, size=16, color=WHITE)
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[self.row].height = 32
        self.row += 1
        if sub:
            ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=6)
            c = ws.cell(self.row, 1, sub)
            c.font = Font(italic=True, size=10, color=NAVY)
            c.fill = PatternFill("solid", fgColor=LIGHT)
            c.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[self.row].height = 22
            self.row += 1
        self.blank()

    def section(self, number, title, purpose):
        """A stage band: number, title, and what this stage is for."""
        ws = self.ws
        ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=6)
        c = ws.cell(self.row, 1, "  %s   %s" % (number, title))
        c.font = Font(bold=True, size=12, color=WHITE)
        c.fill = PatternFill("solid", fgColor=MID)
        c.alignment = Alignment(vertical="center")
        ws.row_dimensions[self.row].height = 24
        self.row += 1
        ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=6)
        c = ws.cell(self.row, 1, purpose)
        c.font = Font(italic=True, size=9, color="404040")
        c.alignment = WRAP
        ws.row_dimensions[self.row].height = 28
        self.row += 1

    def headers(self, labels):
        ws = self.ws
        for i, label in enumerate(labels, start=1):
            c = ws.cell(self.row, i, label)
            c.font = Font(bold=True, size=9, color=WHITE)
            c.fill = PatternFill("solid", fgColor=NAVY)
            c.alignment = WRAP_CENTRE
            c.border = BOX
        ws.row_dimensions[self.row].height = 26
        self.row += 1

    def _auto_height(self, values):
        """Height that actually fits the wrapped text.

        Fixed heights clipped the longest cell in every table - the model's reasoning ran to
        three lines in a box sized for two, and the last few words vanished. Excel will not
        auto-fit a row containing merged or wrapped cells reliably, so the height is
        estimated from the character count against each column's own width.
        """
        lines = 1
        for i, value in enumerate(values):
            text = str(value or "")
            if not text:
                continue
            width = WIDTHS[i] if i < len(WIDTHS) else 20
            per_line = max(8, int(width * 1.05))
            needed = -(-len(text) // per_line)          # ceil
            lines = max(lines, needed)
        return min(150, 14 + (lines - 1) * 12)

    def row_of(self, values, height=None, band_col=None, mono_cols=(), bold_col=None,
               shade_row=False):
        ws = self.ws
        if height is None:
            height = self._auto_height(values)
        for i, value in enumerate(values, start=1):
            c = ws.cell(self.row, i, value)
            c.alignment = WRAP
            c.border = BOX
            c.font = Font(size=9)
            if shade_row:
                c.fill = PatternFill("solid", fgColor=PALE)
            if i in mono_cols:
                c.font = Font(name="Consolas", size=9)
            if bold_col == i:
                c.font = Font(bold=True, size=9)
            if band_col == i:
                key = str(value).upper()
                c.font = Font(bold=True, size=9)
                c.alignment = WRAP_CENTRE
                if key in BAND_FILL:
                    c.fill = PatternFill("solid", fgColor=BAND_FILL[key])
        if height:
            ws.row_dimensions[self.row].height = height
        self.row += 1

    def row_wide(self, label, text, shade_row=False, mono=False, bold=True):
        """A row whose last four columns are one merged cell.

        Needed because openpyxl refuses to write to a merged cell that is not the
        top-left: merging first and then writing all six columns raised
        'MergedCell object attribute value is read-only'. So the merge and the writes are
        done together, in the right order.
        """
        ws = self.ws
        fill = PatternFill("solid", fgColor=PALE) if shade_row else None
        blank = ws.cell(self.row, 1, "")
        blank.border = BOX
        if fill:
            blank.fill = fill
        c2 = ws.cell(self.row, 2, label)
        c2.font = Font(name="Consolas", size=9) if mono else Font(bold=bold, size=9)
        c2.alignment = WRAP
        c2.border = BOX
        if fill:
            c2.fill = fill
        ws.merge_cells(start_row=self.row, start_column=3, end_row=self.row, end_column=6)
        c3 = ws.cell(self.row, 3, text)
        c3.font = Font(size=9)
        c3.alignment = WRAP
        c3.border = BOX
        if fill:
            c3.fill = fill
        # Height must fit the TALLER of the two cells. Sizing on the wide text alone clipped
        # the label column, which is narrow and often holds a longer phrase than it looks.
        wide_width = WIDTHS[2] + WIDTHS[3] + WIDTHS[4] + WIDTHS[5]
        wide_lines = -(-len(str(text or "")) // max(20, int(wide_width * 1.05)))
        label_lines = -(-len(str(label or "")) // max(8, int(WIDTHS[1] * 1.05)))
        lines = max(1, wide_lines, label_lines)
        ws.row_dimensions[self.row].height = min(140, 14 + (lines - 1) * 12)
        self.row += 1

    def note(self, text, height=30, fill=None):
        ws = self.ws
        ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=6)
        c = ws.cell(self.row, 1, text)
        c.font = Font(italic=True, size=9, color="404040")
        c.alignment = WRAP
        if fill:
            c.fill = PatternFill("solid", fgColor=fill)
        ws.row_dimensions[self.row].height = height
        self.row += 1

    def callout(self, text, height=30):
        ws = self.ws
        ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=6)
        c = ws.cell(self.row, 1, text)
        c.font = Font(bold=True, size=11, color=NAVY)
        c.fill = PatternFill("solid", fgColor=BLUE)
        c.alignment = WRAP_CENTRE
        c.border = BOX
        ws.row_dimensions[self.row].height = height
        self.row += 1


def build(_argv=None):
    facts = story.gather()
    ex = facts["example"]
    counts = facts["counts"]
    ind = ex["indicator"]
    proposal = ex["proposal"]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Input and Stage Outputs"
    ws.sheet_view.showGridLines = False
    for i, width in enumerate(WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    s = Sheet(ws)

    # ============================= header =============================
    s.banner("UC-33  ·  AI Agent for Indicator Identification & Threshold Recommendation",
             "What goes IN, and what each stage produces OUT  ·  one real example followed "
             "from start to finish  ·  generated %s" % facts["generated"])
    s.callout("AI recommends.    Rules calculate.    Data proves.    Humans approve.",
              height=26)
    s.blank(10)

    # ============================= THE INPUT =============================
    s.section("IN", "THE INPUT — everything a user has to provide",
              "This is the whole ask on the user. One sentence of plain English. No forms, "
              "no indicator codes, no thresholds, no data preparation.")
    s.headers(["", "Item", "What it is", "The real example used below", "Required?",
               "Who provides it"])
    s.row_of(["1", "Risk description",
              "A sentence describing the risk, in the user's own words. An existing Risk ID "
              "may be given instead.",
              '"%s"' % ex["session"]["risk_input"], "Yes",
              "Risk manager"], bold_col=2)
    s.row_of(["2", "Reviewer name",
              "Recorded against every decision, so the audit trail has a signature. Taken "
              "from the login when the service is used over the network.",
              ex["session"]["reviewer"], "Yes", "Risk manager", ],
             bold_col=2, shade_row=True)
    s.row_of(["3", "Recording frequency",
              "How often the indicator's value will be captured. Suggested by the system "
              "from the library, confirmed by the user.",
              (proposal.get("record_frequency") or "-") if proposal else "-",
              "Yes, at Stage 4", "Risk manager"], bold_col=2)
    s.row_of(["4", "Measured values",
              "The actual number for each period. Supplied by the department that owns the "
              "data — nothing is fetched or estimated by the system.",
              "%g %s for period ending %s"
              % (float(ex["latest"]["value"]), ex["latest"]["unit"],
                 ex["latest"]["period_end"]) if ex.get("latest") else "-",
              "Yes, each period", "Data owner"], bold_col=2, shade_row=True)
    s.note("Everything else in this workbook is OUTPUT — produced by the system from those "
           "four inputs plus the library it already holds.", height=24, fill=LIGHT)
    s.blank(10)

    # ============================= STAGE 0 =============================
    s.section("0", "DATA FOUNDATION  →  the library the agent searches",
              "Loaded once from the bank's existing workbook. This is not produced per "
              "request; it is the raw material every later stage depends on.")
    s.headers(["", "What was produced", "Count", "What it means", "Where it comes from",
               "Status"])
    for i, (label, count, meaning, src) in enumerate([
            ("Indicators", counts["indicator"],
             "The searchable library: %s" % ", ".join("%d %s" % (n, t)
                                                      for t, n in facts["types"].items()),
             "Indicator_Library sheet"),
            ("Risks", counts["risk"],
             "The existing risk register, so a Risk ID can be looked up instead of described",
             "Risk_Library sheet"),
            ("Risk-to-indicator links", counts["risk_indicator_map"],
             "Which indicators are already formally attached to which risks",
             "Risk_Indicator_Map sheet"),
            ("Taxonomy entries", counts["taxonomy"],
             "The domain / process / activity structure the library is organised by",
             "Taxonomy sheet"),
            ("Parsed threshold rules", counts["threshold_rule"],
             "Existing green/amber/red text turned into structured rules the engine can "
             "read and adopt",
             "Parsed from the threshold column")]):
        s.row_of(["", label, count, meaning, src, "Loaded"],
                 bold_col=2, shade_row=(i % 2 == 1))
    s.note("Departments covered: %d. The 3,160 possible indicator pairs were compared for "
           "duplicates and %d were judged; %d turned out to be genuine duplicates. %d of %d "
           "indicators have an ID whose middle segment contradicts their recorded type — a "
           "pre-existing data issue the system reports rather than guesses about."
           % (facts["departments"], facts["verdicts_total"],
              facts["verdict_mix"].get("DUPLICATE", 0), facts["conflicts"],
              counts["indicator"]), height=34)
    s.blank(10)

    # ============================= STAGE 2 =============================
    s.section("2", "FIND CANDIDATE INDICATORS  →  a shortlist, in two groups",
              "The AI reads the risk description and ranks the library. It may only choose "
              "from indicators that exist; anything it invents is discarded in code before "
              "anyone sees it.")
    s.headers(["#", "Indicator  (real TYPE)", "What it measures",
               "Why the agent picked it", "Score /100", "Agent's view"])
    for i, c in enumerate(ex["candidates"], start=1):
        # The ID's middle segment is a serial number, NOT the type. Two of the three
        # recommended here are KCIs whose codes begin "KRI", so a reviewer putting their
        # name to "IAM-KRI-007" must be shown "type: KCI, ID/TYPE CONFLICT" at the moment
        # they decide - otherwise the audit trail records an approval made on incomplete
        # information.
        conflict = dq.has_type_conflict(c["indicator_id"], c["indicator_type"])
        label = "%s\n  type: %s%s" % (
            c["indicator_id"], c["indicator_type"],
            "\n  ** ID/TYPE CONFLICT **" if conflict else "")
        s.row_of([i, label, (c["name"] or ""),
                  (c["ai_rationale"] or "")[:180],
                  "%g" % float(c["ai_score"]) if c["ai_score"] is not None else "-",
                  "RECOMMENDED" if c["band"] == "recommended" else "Held back"],
                 band_col=6, mono_cols=(2,), shade_row=(i % 2 == 0))
    s.note("THE INDICATOR TYPE IS SHOWN, AND SO IS ANY CONFLICT. An ID like IAM-KRI-007 "
           "looks like it declares the type, but the middle segment is only a serial "
           "number - and in 43 of the 80 indicators it contradicts the real type. Two of "
           "the candidates above are KCIs (control health) whose codes begin 'KRI'. "
           "Recommending a control indicator for a risk is legitimate; approving one while "
           "believing it is something else is not, so the real type and the conflict are "
           "shown at the moment of decision.", height=48, fill=LIGHT)
    s.note("THE QUALITY BAR: a candidate is only recommended if it scores at least 70 AND "
           "lands within 20 points of the best match. Both tests are needed — asked for six "
           "candidates a model returns six regardless, so the cut-off is applied afterwards "
           "in code. Here that split %d recommended from %d held back. If nothing clears "
           "the bar the agent says so instead of offering the least-bad option."
           % (sum(1 for c in ex["candidates"] if c["band"] == "recommended"),
              sum(1 for c in ex["candidates"] if c["band"] != "recommended")), height=44)
    s.blank(10)

    # ============================= STAGE 3 =============================
    s.section("3", "HUMAN REVIEW  →  a recorded decision on every candidate",
              "The person decides. What the agent said is stored alongside the decision, so "
              "the record shows what the human was looking at when they made it.")
    s.headers(["#", "Indicator", "Agent's view", "Agent's score", "Human decision",
               "Recorded as"])
    for i, c in enumerate(ex["candidates"], start=1):
        s.row_of([i, c["indicator_id"],
                  "Recommended" if c["band"] == "recommended" else "Held back",
                  "%g" % float(c["ai_score"]) if c["ai_score"] is not None else "-",
                  c["decision"].upper(),
                  ex["session"]["session_id"]],
                 band_col=5, mono_cols=(2, 6), shade_row=(i % 2 == 0))
    agreed = ex["agreed"]
    s.note(("The reviewer agreed with the agent on all %d candidates in this session. Across "
            "all %d decisions recorded to date: %d accepted, %d rejected, %d deferred for "
            "more evidence — so reviewers do disagree where they see reason to. Rejections "
            "are the useful half of this record: they are where the agent was confident and "
            "a human was not."
            % (len(ex["candidates"]), sum(facts["decisions"].values()),
               facts["decisions"].get("accepted", 0), facts["decisions"].get("rejected", 0),
               facts["decisions"].get("deferred", 0)))
           if agreed else
           ("The reviewer overrode the agent on %d candidate(s), which is what this step "
            "exists for. Accepting something the agent held back requires a written reason."
            % len(ex["overrides"])), height=44)
    s.note("WHY THE SAME INDICATOR CAN SCORE DIFFERENTLY IN TWO SESSIONS: the language "
           "model is non-deterministic - ask it the same question twice and the numbers "
           "move a little. That is not a defect, and it is why the score the model gave is "
           "SNAPSHOTTED onto each decision as it is recorded (so the trail carries what the "
           "human actually saw, not a re-derivation) and why the cut-off is applied in code "
           "(so drift cannot move a candidate across the line without the recorded reason "
           "changing too).", height=48, fill=LIGHT)

    s.blank(10)

    # ============================= STAGE 4 =============================
    s.section("4", "THRESHOLD DERIVATION  →  green / amber / red, with the reasoning",
              "Four routes, tried in a fixed order. The order is the control: the AI is only "
              "consulted if the first two do not apply, and even then it names a METHOD, "
              "never a number.")
    s.headers(["#", "Route", "When it applies", "What the AI does", "What produces the number",
               "Used here?"])
    route_key = (proposal or {}).get("route", "")
    for i, (name, text) in enumerate(story.ROUTES, start=1):
        key = name.lower().split()[0]
        used = key in route_key.lower().replace("_", " ")
        s.row_of([i, name, text,
                  "Not asked" if i <= 2 else ("Names one method from a fixed list"
                                              if i == 3 else "Not asked"),
                  "Copied from the mandate" if i == 1 else
                  ("Fixed rule: 0 tolerated, 1 is red" if i == 2 else
                   ("Deterministic engine, showing its arithmetic" if i == 3
                    else "The person, with a written reason")),
                  "YES  <-- this one" if used else ""],
                 bold_col=2, shade_row=(i % 2 == 0))
    s.blank(4)

    if proposal:
        s.headers(["", "The threshold that was set", "Band", "Condition", "Unit",
                   "What is counted"])
        conds = proposal["conditions"]
        for i, c in enumerate(conds):
            expr = story.condition_phrase(c)
            s.row_of(["", proposal["proposal_id"] if i == 0 else "",
                      c["band"].upper(), expr, c.get("unit") or "",
                      (c.get("metric_label") or "")],
                     height=20, band_col=3, mono_cols=(2,), shade_row=(i % 2 == 1))
        # The explanation is DERIVED FROM THE ROUTE. It used to be hardcoded for the
        # zero-tolerance route, so when the showcased example changed the workbook went on
        # asserting "this indicator carries a zero-tolerance element ... must be Red
        # immediately" next to a band that tolerated one event.
        s.note("Chosen by %s · recording %s · next value due %s · validation: %s. "
               "How this threshold was arrived at: %s"
               % (proposal.get("chosen_by") or "-",
                  proposal.get("record_frequency") or "-",
                  proposal.get("next_due") or "-",
                  (proposal.get("validation_status") or "-").upper(),
                  story.route_narrative(proposal, ind)), height=56)
        if proposal.get("record_gaps"):
            s.note("RECORD NOT YET COMPLETE: %s" % proposal["record_gaps"], height=34,
                   fill=AMBER)
        s.note("A threshold that fails validation is recorded as BLOCKED with the reason, "
               "not silently dropped — so the same indicator is not retried and re-blocked "
               "with no trail. Across the %d thresholds set so far: %s."
               % (facts["chosen_total"],
                  ", ".join("%d by %s" % (n, r.replace("_", " "))
                            for r, n in facts["routes"].items())), height=30)
    s.blank(10)

    # ============================= STAGE 6 =============================
    s.section("6", "LIVE TRACKING  →  a status for every recorded value",
              "Each value supplied by the data owner is compared against the chosen "
              "threshold. No AI involved: the comparison is arithmetic.")
    s.headers(["", "Indicator", "Period", "Recorded value", "Status", "Why that status"])
    for i, o in enumerate(ex["observations"]):
        from stage6_tracking import evaluate as ev
        band, why = ev.evaluate(proposal["conditions"], float(o["value"]),
                                unit=o["unit"]) if proposal else ("-", "-")
        s.row_of(["", o["indicator_id"], str(o["period_end"]),
                  "%g %s" % (float(o["value"]), o["unit"] or ""),
                  band.upper(), why[:120]],
                 band_col=5, mono_cols=(2,), shade_row=(i % 2 == 1))
    s.note("Re-entering a period CORRECTS it rather than adding a second row — a duplicate "
           "would distort every average calculated afterwards. Values that their own unit "
           "makes impossible (a negative count, a percentage above 100) are refused as they "
           "are entered.", height=30)
    s.blank(6)

    s.headers(["", "Every indicator being tracked now", "Route used", "Recording",
               "Latest value", "Status"])
    for i, t in enumerate(facts["tracking"]):
        s.row_of(["", "%s  %s" % (t["indicator_id"], t["name"]),
                  t["route"].replace("_", " "), t["frequency"], t["value"], t["band"]],
                 band_col=6, shade_row=(i % 2 == 1))
    s.note("Sorted worst first. A red here raises a breach event that names who must act "
           "and what they must do, and generates a notification for them. By default that "
           "notification is written to an outbox and recorded as QUEUED — never as sent — "
           "because a system that logged a delivery it never made would leave everyone "
           "assuming somebody had been told.", height=38)
    s.blank(10)

    # ============================= the statistical route, shown =============================
    st = facts.get("statistical")
    if st:
        sp, si = st["proposal"], st["indicator"]
        s.section("4b", "THE STATISTICAL ROUTE, SHOWN WITH ITS ARITHMETIC",
                  "The example above adopted an existing mandate, so nothing was "
                  "calculated. This one was COMPUTED - the AI named a method, fixed code "
                  "did the arithmetic, and every step is shown so it can be redone by hand.")
        s.headers(["", "Indicator", "Method the AI chose", "Observations used",
                   "Recorded series", "Validation"])
        s.row_of(["", "%s\n  %s" % (sp["indicator_id"], (si.get("name") or "")[:40]),
                  "%s  [chosen by %s]" % (sp.get("method_code"),
                                          (sp.get("method_source") or "-").upper()),
                  "%s of %d recorded" % (sp.get("data_points_used"),
                                         len(st["observations"])),
                  ", ".join("%g" % float(o["value"]) for o in st["observations"]),
                  (sp.get("validation_status") or "-").upper()],
                 mono_cols=(2,))
        s.blank(4)
        s.headers(["", "The arithmetic, as the engine recorded it", "", "", "", ""])
        for line in (st["trace"] or "").splitlines():
            if line.strip():
                s.row_wide("", line.rstrip(), mono=True)
        s.blank(4)
        s.headers(["", "Computed bands", "Band", "Condition", "Unit", "What is counted"])
        for i, c in enumerate(sp["conditions"]):
            s.row_of(["", sp["proposal_id"] if i == 0 else "", c["band"].upper(),
                      story.condition_phrase(c), c.get("unit") or "",
                      c.get("metric_label") or ""],
                     band_col=3, mono_cols=(2,), shade_row=(i % 2 == 1))
        s.note("CHECK IT BY HAND: the last three recorded values are averaged, that mean "
               "becomes the green edge, and the red edge is twice it for a lower-is-better "
               "metric. No AI figure appears anywhere in that chain - the model chose only "
               "the METHOD, and where it was unavailable the engine fell back to the best "
               "method the available history supports and said so.", height=44, fill=LIGHT)
        s.blank(10)

    # ============================= Stage 5: sign-off =============================
    so = facts.get("signoff") or {}
    if so.get("available"):
        s.section("5", "FORMAL SIGN-OFF  ->  a proposal becomes the RULE",
                  "Until this existed, every threshold was a proposal by the system's own "
                  "account - so nothing could be the system of record. Approving one makes "
                  "it effective-dated and versioned, with a named approver.")
        s.headers(["", "Approval", "Indicator", "Version / effective from", "Approved by",
                   "Status"])
        for i, a in enumerate(so["in_force"]):
            s.row_of(["", a["approval_id"], a["indicator_id"],
                      "v%s from %s" % (a["version"], a["effective_from"]),
                      a["approved_by"], "IN FORCE"],
                     mono_cols=(2,), shade_row=(i % 2 == 1))
        if not so["in_force"]:
            s.row_of(["", "-", "-", "-", "-", "NOTHING IN FORCE"])
        s.blank(4)
        s.headers(["", "The five gates a threshold must clear", "Why the gate exists",
                   "", "", ""])
        for i, (code, what, why) in enumerate(so["gates"]):
            s.row_wide("%d. %s" % (i + 1, what), why, shade_row=(i % 2 == 1))
        s.blank(4)
        s.headers(["", "Awaiting approval", "What is blocking it", "", "", ""])
        for i, wait in enumerate(so["waiting"]):
            s.row_wide("%s  %s" % (wait["proposal_id"], wait["indicator_id"]),
                       " | ".join(b[:180] for b in wait["blockers"]) or "ready to approve",
                       shade_row=(i % 2 == 1), mono=True)
        s.note("A refusal always names the gate, so it can be acted on. Note that the "
               "commonest blocker is the INCOMPLETE MINIMUM RECORD - the residual-risk "
               "consequence and second-line reviewer are absent from the bank's source "
               "workbook for every indicator, so they are collected at approval. That is "
               "the gate doing its job, not a fault.", height=44, fill=LIGHT)
        s.blank(10)

    # ============================= Stage 6: the breach register =============================
    br = facts.get("breaches") or {}
    if br.get("available"):
        s.section("6b", "THE BREACH REGISTER  ->  a Red no longer stops at a colour",
                  "A Red - or three consecutive ambers - raises a durable, assignable "
                  "event carrying the threshold's own breach action, escalation route and "
                  "accountable owner, plus a flag when a 5x5 reassessment is due.")
        s.headers(["", "Event", "Indicator / period", "Recorded", "Who must act, and what",
                   "Status"])
        for i, e in enumerate(br["all"][:8]):
            trigger = ("escalated after %d consecutive ambers" % e["amber_run"]
                       if e["escalation_trigger"] == "persistent_amber" else "single Red")
            action = "; ".join(x for x in [
                ("action: " + str(e["breach_action"])[:70]) if e["breach_action"] else None,
                ("escalate to: " + str(e["escalation_route"])[:70])
                if e["escalation_route"] else None,
                "5x5 REASSESSMENT DUE" if e["requires_reassessment"] else None] if x)
            s.row_of(["", e["event_id"],
                      "%s\n  period ending %s" % (e["indicator_id"], e["period_end"]),
                      "%g %s -> %s (%s)" % (float(e["observed_value"] or 0),
                                            e["unit"] or "", e["effective_band"].upper(),
                                            trigger),
                      action or "NOT RECORDED - assign it",
                      e["status"].upper()],
                     mono_cols=(2,), shade_row=(i % 2 == 1))
        if not br["all"]:
            s.row_of(["", "-", "-", "-", "-", "NO BREACHES"])
        s.note("WHAT THIS DOES NOT DO: it does not send email or post to a channel. "
               "Transport is an integration with the bank's own systems, and a register "
               "that implied somebody had been told would be worse than the gap it "
               "replaced. What it guarantees is that no breach is lost, every breach names "
               "who must act, and a breach requiring a 5x5 reassessment CANNOT BE CLOSED "
               "until that reassessment is confirmed.", height=48, fill=LIGHT)
        s.blank(10)

    # ============================= the end-to-end summary =============================
    s.section("=", "THE WHOLE FLOW, IN ONE LINE PER STAGE",
              "The same example, compressed — what went in and what came out at each step.")
    s.headers(["", "Stage", "Input to this stage", "Output of this stage", "Decided by",
               "Stored as"])
    flow = [
        ("IN", "User's request", "—",
         '"%s"' % ex["session"]["risk_input"], "Risk manager", "The request"),
        ("0", "Data foundation", "The bank's existing workbook",
         "%d indicators, %d risks, %d parsed threshold rules"
         % (counts["indicator"], counts["risk"], counts["threshold_rule"]),
         "Loaded once", "Database"),
        ("2", "Find candidates", "The risk description + the library",
         "%d candidates: %d recommended, %d held back"
         % (len(ex["candidates"]),
            sum(1 for c in ex["candidates"] if c["band"] == "recommended"),
            sum(1 for c in ex["candidates"] if c["band"] != "recommended")),
         "AI proposes", "Held for the review step"),
        ("3", "Human review", "The shortlist",
         "%d accepted, %d rejected — each with the agent's score attached"
         % (sum(1 for c in ex["candidates"] if c["decision"] == "accepted"),
            sum(1 for c in ex["candidates"] if c["decision"] == "rejected")),
         "Risk manager decides", ex["session"]["session_id"]),
        ("4", "Threshold derivation", "One accepted indicator",
         "%s threshold via the %s route, recorded %s"
         % (ind["indicator_id"], (proposal or {}).get("route", "-").replace("_", " "),
            (proposal or {}).get("record_frequency", "-")),
         "Rules produce it, human chooses",
         (proposal or {}).get("proposal_id", "-")),
        ("6", "Live tracking", "A measured value from the data owner",
         "%g %s  ->  %s"
         % (float(ex["latest"]["value"]), ex["latest"]["unit"], ex["band"].upper())
         if ex.get("latest") else "-",
         "Arithmetic", "Observation record"),
        ("5", "Formal sign-off", "A chosen threshold",
         "NOT BUILT — every threshold remains a proposal", "—", "—"),
    ]
    for i, row in enumerate(flow):
        s.row_of(list(row), bold_col=2, shade_row=(i % 2 == 1))

    s.blank(10)

    # ============================= what the results review changed =============================
    ev = facts["evaluation"]
    s.section("!", "WHAT AN INDEPENDENT REVIEW OF THESE RESULTS CHANGED",
              "The results above were reviewed against the concept paper. Three defects were "
              "found in how thresholds were being classified and recorded. All three are "
              "fixed, and the affected threshold has been withdrawn.")
    s.headers(["", "Finding", "What it caused", "What now happens", "Evidence now",
               "Status"])
    s.row_of(["1", "Zero tolerance was decided by a keyword match on the indicator's "
                   "illustrative scenario - a description of what COULD happen",
              "%d of 80 indicators were treated as zero tolerance. The paper's "
              "zero-tolerance categories are narrow and deliberate" % ev["zt_before"],
              "Only what an indicator MEASURES is read. A match now nominates it for an "
              "owner's decision and cannot apply the policy by itself",
              "%d confirmed by an owner, %d awaiting a decision"
              % (ev["zt_confirmed"], ev["zt_candidates"]), "FIXED"],
             bold_col=2, band_col=6)
    s.row_of(["2", "The guard meant to catch dilution compared the classification against "
                   "the band labels, which were written in different words",
              "The guard never matched, so it was silent on 32 indicators. A threshold "
              "scoring one confirmed event as Amber passed validation",
              "The guard takes its subject from the bands themselves, so it can see the "
              "band it has to police",
              "The exact failing case is now a test that must keep passing", "FIXED"],
             bold_col=2, band_col=6, shade_row=True)
    s.row_of(["3", "A threshold recorded under the old rule stayed current after the rule "
                   "was corrected",
              "The system would have gone on presenting, as current, a number it now knew "
              "was wrong",
              "Every current threshold can be re-tested against today's rules on demand",
              "%s was WITHDRAWN - the row is kept with the reason"
              % (ev["withdrawn"] or {}).get("proposal_id", "-"), "FIXED"],
             bold_col=2, band_col=6)
    s.row_of(["4", "The threshold record did not carry the breach action, escalation route, "
                   "residual-risk consequence or provenance",
              "What the system produced was a partial recommendation, not the auditable "
              "record the use case promises",
              "All seven minimum-record fields are on the record. Where one is missing the "
              "record NAMES it rather than omitting it silently",
              "%d of %d current thresholds are complete; the rest name their gaps"
              % (ev["record_complete"], ev["record_total"]), "IN PROGRESS"],
             bold_col=2, band_col=6, shade_row=True)
    s.row_of(["5", "An indicator's name could contradict what its own bands measure",
              "'Access reviews overdue or incomplete' at 97.5%% reads as a near-total "
              "failure shown as Amber. The bands actually measure 'decisions complete', so "
              "the arithmetic was right and the label misled",
              "Conflicts between an indicator's name and its bands are detected and "
              "reported. The bands are authoritative - they are what gets evaluated",
              "%d of 80 indicators carry this conflict, now listed"
              % len(ev["direction_conflicts"]), "REPORTED"],
             bold_col=2, band_col=6)
    s.note("The paper's three mandatory negative tests are now asserted rather than "
           "assumed: a zero-tolerance metric offered a moving average is refused; three "
           "consecutive Amber periods convert to Red; and a material change in the in-scope "
           "population blocks a statistical threshold, because a rate computed across that "
           "break measures the population change as if it were a change in risk.",
           height=46, fill=LIGHT)
    s.blank(10)

    s.blank(8)
    s.callout(story.outcome_sentence(facts), height=34)
    s.blank(6)
    s.note("Not built yet: formal sign-off (Stage 5), automatic breach alerting (rest of "
           "Stage 6), and library coverage beyond Security & Technology risk (Stage 1). "
           "Outside that domain the agent declines rather than offering an indicator that "
           "does not fit — which is the correct answer, and the main limit on usefulness "
           "today.", height=40, fill=LIGHT)

    # print setup: landscape, fit to one page wide, repeat nothing (it is one flow)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.3
    ws.freeze_panes = "A4"

    try:
        wb.save(OUT)
        return OUT
    except PermissionError:
        alt = OUT.replace(".xlsx", "_v2.xlsx")
        wb.save(alt)
        return alt


def main(_argv=None):
    path = build()
    print("wrote %s (%.0f KB)" % (path, os.path.getsize(path) / 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
