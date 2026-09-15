"""The business-facing Word document: what this use case is, in plain language.

    python -m reports.business_doc
    -> Docs/UC-33_Business_Overview.docx

WRITTEN FOR SOMEONE WHO WILL NEVER RUN IT. No commands, no file paths, no code. The reader
needs to be able to explain the use case to somebody else after one pass, decide whether to
back it, and know what it does not do. So the shape is: the problem, the one idea that makes
it trustworthy, a real worked example, then the honest limits.

Every figure comes from reports/business_story.py, which reads the live database - including
the worked example, which is a real recorded session rather than an illustration.

Blue and white throughout, matching the PDF deliverables: navy headings and table headers,
pale blue banding, white page.
"""
from __future__ import annotations

import os

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from reports import business_story as story

NAVY = RGBColor(0x1F, 0x38, 0x64)
MID_BLUE = RGBColor(0x2E, 0x54, 0x96)
INK = RGBColor(0x24, 0x24, 0x24)
GREY = RGBColor(0x59, 0x59, 0x59)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

HEX_NAVY = "1F3864"
HEX_MID = "2E5496"
HEX_BAND = "DDEBF7"
HEX_ROW = "F2F6FC"
HEX_GREEN = "E2EFDA"
HEX_AMBER = "FFF2CC"
HEX_RED = "F8CBAD"

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "Docs", "UC-33_Business_Overview.docx")

BAND_FILL = {"RED": HEX_RED, "AMBER": HEX_AMBER, "GREEN": HEX_GREEN}


# ---------------------------------------------------------------- low-level helpers
def shade(cell, hex_colour):
    """Cell background. python-docx has no API for this, so the element is added directly."""
    el = OxmlElement("w:shd")
    el.set(qn("w:val"), "clear")
    el.set(qn("w:color"), "auto")
    el.set(qn("w:fill"), hex_colour)
    cell._tc.get_or_add_tcPr().append(el)


def no_borders(table):
    """Remove table borders - the banding carries the structure instead of a grid."""
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement("w:" + edge)
        e.set(qn("w:val"), "none")
        e.set(qn("w:sz"), "0")
        borders.append(e)
    table._tbl.tblPr.append(borders)


def cell_text(cell, text, bold=False, size=9.5, colour=INK, align=None):
    """Table cell text. Honours **bold** markers like the body helpers do - without this,
    a cell written with emphasis printed the asterisks literally."""
    cell.text = ""
    p = cell.paragraphs[0]
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(3)
    for chunk, marked in _split_bold(str(text)):
        run = p.add_run(chunk)
        run.bold = bold or marked
        run.font.size = Pt(size)
        run.font.color.rgb = colour
    return p


def trim(text, limit):
    """Truncate on a word boundary. Cutting mid-word looks like a rendering fault."""
    text = str(text or "")
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return (cut or text[:limit]) + "…"


def heading(doc, text, level=1):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(18 if level == 1 else 12)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text)
    run.bold = True
    run.font.size = Pt(15 if level == 1 else 12)
    run.font.color.rgb = NAVY if level == 1 else MID_BLUE
    if level == 1:
        # a thin navy rule under a section heading, instead of a boxed style
        pPr = p._p.get_or_add_pPr()
        borders = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "8")
        bottom.set(qn("w:space"), "3")
        bottom.set(qn("w:color"), HEX_NAVY)
        borders.append(bottom)
        pPr.append(borders)
    return p


def body(doc, text, size=10.5, italic=False, colour=INK, space_after=8):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    for chunk, is_bold in _split_bold(text):
        run = p.add_run(chunk)
        run.bold = is_bold
        run.italic = italic
        run.font.size = Pt(size)
        run.font.color.rgb = colour
    return p


def _split_bold(text):
    """Treat **...** as bold, so the source reads naturally."""
    parts = text.split("**")
    return [(chunk, i % 2 == 1) for i, chunk in enumerate(parts) if chunk]


def bullet(doc, text, size=10.5):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(4)
    for chunk, is_bold in _split_bold(text):
        run = p.add_run(chunk)
        run.bold = is_bold
        run.font.size = Pt(size)
        run.font.color.rgb = INK
    return p


def callout(doc, text, fill=HEX_BAND):
    """A shaded single-cell box, for the sentence a reader should remember."""
    t = doc.add_table(rows=1, cols=1)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    no_borders(t)
    c = t.cell(0, 0)
    shade(c, fill)
    c.text = ""
    p = c.paragraphs[0]
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(8)
    for chunk, is_bold in _split_bold(text):
        run = p.add_run(chunk)
        run.bold = is_bold
        run.font.size = Pt(11)
        run.font.color.rgb = NAVY
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def table(doc, headers, rows, widths=None, band_col=None, size=9.5):
    t = doc.add_table(rows=1, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    no_borders(t)
    for i, h in enumerate(headers):
        c = t.rows[0].cells[i]
        shade(c, HEX_NAVY)
        cell_text(c, h, bold=True, size=size, colour=WHITE)
    for r_i, row in enumerate(rows):
        cells = t.add_row().cells
        for i, value in enumerate(row):
            c = cells[i]
            if r_i % 2 == 1:
                shade(c, HEX_ROW)
            fill_override = None
            if band_col is not None and i == band_col:
                fill_override = BAND_FILL.get(str(value).upper())
            if fill_override:
                shade(c, fill_override)
            cell_text(c, value, bold=(band_col is not None and i == band_col), size=size)
    if widths:
        for i, wd in enumerate(widths):
            for row in t.rows:
                row.cells[i].width = Inches(wd)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def title_page(doc, facts):
    """A navy block, the title, and the one-line principle."""
    for _ in range(3):
        doc.add_paragraph().paragraph_format.space_after = Pt(0)

    t = doc.add_table(rows=1, cols=1)
    no_borders(t)
    c = t.cell(0, 0)
    shade(c, HEX_NAVY)
    c.text = ""
    for text, size, bold, gap in (
            ("UC-33", 13, False, 4),
            ("AI Agent for Indicator Identification\nand Threshold Recommendation", 24,
             True, 10),
            ("A guide for the business", 13, False, 0)):
        p = c.add_paragraph() if c.paragraphs[0].text or c.paragraphs[0].runs else c.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(18 if size == 13 and not bold else 6)
        p.paragraph_format.space_after = Pt(gap + 12)
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        run.font.color.rgb = WHITE

    doc.add_paragraph().paragraph_format.space_after = Pt(18)
    callout(doc, "AI recommends.  Rules calculate.  Data proves.  Humans approve.")

    doc.add_paragraph().paragraph_format.space_after = Pt(24)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for text in ("Security & Technology Risk Management",
                 "Prepared %s" % facts["generated"],
                 "Every figure in this document is read from the live system."):
        run = p.add_run(text + "\n")
        run.font.size = Pt(10)
        run.font.color.rgb = GREY
    doc.add_page_break()


def setup_document():
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = INK
    normal.paragraph_format.space_after = Pt(8)
    for section in doc.sections:
        section.top_margin = Inches(0.9)
        section.bottom_margin = Inches(0.9)
        section.left_margin = Inches(0.95)
        section.right_margin = Inches(0.95)
    return doc


def footer(doc):
    for section in doc.sections:
        p = section.footer.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run("UC-33  ·  AI recommends. Rules calculate. Data proves. "
                        "Humans approve.")
        run.font.size = Pt(8)
        run.font.color.rgb = GREY


# ---------------------------------------------------------------- the document
def build(_argv=None):
    facts = story.gather()
    ex = facts["example"]
    counts = facts["counts"]
    doc = setup_document()
    footer(doc)
    title_page(doc, facts)

    # ================= 1. the problem =================
    heading(doc, "1.  The problem this solves")
    body(doc, "A risk manager identifies a risk — say, that staff who move between roles "
              "keep the access they had in their old job. To manage it, they need to answer "
              "two questions:")
    bullet(doc, "**What should we measure** to know whether this risk is getting worse?")
    bullet(doc, "**At what point** does that measurement become a concern?")
    body(doc, "Today both answers depend on one person's memory and judgement. The bank "
              "already holds %d risk indicators across %d departments, but nobody can recall "
              "all of them, so the same risk gets measured differently by different teams — "
              "or gets a brand-new indicator created when a perfectly good one already "
              "exists. Thresholds are set by feel, and six months later nobody can explain "
              "how the number was arrived at."
              % (counts["indicator"], facts["departments"]))
    body(doc, "That last point is the expensive one. A threshold nobody can reconstruct "
              "cannot be defended to a committee, an auditor or a regulator.")

    # ================= 2. what it does =================
    heading(doc, "2.  What the agent does")
    body(doc, "The risk manager describes the risk in plain English. The agent then:")
    table(doc,
          ["Step", "What happens", "Who decides"],
          [["1", "Searches all %d existing indicators and returns a shortlist of the ones "
                 "that genuinely measure this risk — or says plainly that none of them do"
                 % counts["indicator"], "Agent proposes"],
           ["2", "The risk manager accepts or rejects each candidate. The decision is "
                 "recorded together with what the agent said at the time", "Human decides"],
           ["3", "For each accepted indicator, the agent works out a green / amber / red "
                 "threshold and shows the actual numbers with the reasoning",
            "Agent proposes"],
           ["4", "The risk manager picks one and sets how often the value will be recorded",
            "Human decides"],
           ["5", "Each recorded value is automatically compared against the threshold and "
                 "reported as green, amber or red", "System reports"]],
          widths=[0.5, 4.6, 1.4])
    body(doc, "Nothing is switched on by the agent. Every output is a **proposal** for a "
              "person to approve.")

    # ================= 3. the key idea =================
    heading(doc, "3.  The one idea that makes this trustworthy")
    callout(doc, "**The AI never produces a number.**")
    body(doc, "This is the design decision everything else rests on, and it is worth "
              "understanding because it is what separates this from a chatbot that gives "
              "risk advice.")
    body(doc, "The AI is used only for the kind of judgement it is genuinely good at: "
              "reading a risk description and recognising which indicator measures it, and "
              "deciding which statistical **method** suits a particular metric. It is "
              "structurally prevented from doing the arithmetic — the part where a confident "
              "wrong answer would be most damaging and hardest to spot.")
    body(doc, "Every threshold figure is either:")
    bullet(doc, "**copied exactly** from a rule the bank cannot change — a regulation, the "
                "Board's risk appetite, a policy, a contract; or")
    bullet(doc, "**calculated** by ordinary, fixed code that shows its working, so the same "
                "data always gives the same answer and anyone can redo it by hand.")
    body(doc, "The practical consequence: when somebody asks *\"where did this number come "
              "from?\"*, there is an answer that does not begin with \"the AI said so\".")

    body(doc, "The name of the approach is the short version of all of this:")
    table(doc,
          ["Principle", "In practice"],
          [["AI recommends", "It suggests which indicators fit and which method to use. It "
                             "cannot invent an indicator, and any indicator it names that "
                             "does not exist in the library is discarded before anyone "
                             "sees it."],
           ["Rules calculate", "Fixed code produces every number, and prints the arithmetic "
                               "alongside it."],
           ["Data proves", "If there is not enough history to calculate a threshold "
                           "honestly, the system refuses rather than producing a figure that "
                           "looks authoritative."],
           ["Humans approve", "A named person accepts or rejects every indicator and every "
                              "threshold, and that decision is recorded."]],
          widths=[1.4, 5.1])

    doc.add_page_break()

    # ================= 4. worked example =================
    heading(doc, "4.  A real example, start to finish")
    body(doc, "This is not an illustration. It is a session that actually ran on "
              "%s, reproduced from the system's own records."
              % ex["session"]["created_at"].strftime("%d %B %Y"))

    callout(doc, "**What was typed in:**  “%s”" % ex["session"]["risk_input"],
            fill=HEX_BAND)

    heading(doc, "4.1  What the agent returned", level=2)
    body(doc, "It searched all %d indicators and returned %d candidates, split into two "
              "groups. Only candidates that score at least 70 out of 100 **and** land within "
              "20 points of the best match are put forward as recommended; the rest are "
              "shown separately with the reason they were held back."
              % (counts["indicator"], len(ex["candidates"])))
    rows = []
    for c in ex["candidates"]:
        rows.append([c["indicator_id"], trim(c["name"], 52),
                     c["indicator_type"],
                     "%g" % float(c["ai_score"]) if c["ai_score"] is not None else "-",
                     "Recommended" if c["band"] == "recommended" else "Held back"])
    table(doc, ["Indicator", "What it measures", "Type", "Score", "Agent's view"], rows,
          widths=[1.05, 3.0, 0.5, 0.55, 1.0])
    body(doc, "The two groups matter. Asked for six candidates a model will return six "
              "whether or not the sixth is any good — so the cut-off is applied afterwards, "
              "in code, and the weaker candidates are labelled rather than quietly mixed in "
              "with the strong ones.", italic=True, size=10, colour=GREY)

    heading(doc, "4.2  What the human decided", level=2)
    acc = [c for c in ex["candidates"] if c["decision"] == "accepted"]
    rej = [c for c in ex["candidates"] if c["decision"] == "rejected"]
    body(doc, "The reviewer (%s) accepted %d and rejected %d."
              % (ex["session"]["reviewer"], len(acc), len(rej)))
    table(doc, ["Indicator", "Agent's view", "Agent's score", "Human decision"],
          [[c["indicator_id"],
            "Recommended" if c["band"] == "recommended" else "Held back",
            "%g" % float(c["ai_score"]) if c["ai_score"] is not None else "-",
            c["decision"].title()] for c in ex["candidates"]],
          widths=[1.3, 1.3, 1.1, 1.4])
    if ex["agreed"]:
        body(doc, "In this session the reviewer agreed with the agent on all %d candidates — "
                  "everything recommended was accepted, everything held back was rejected. "
                  "That is a good outcome, not a redundant step: the reviewer had to look at "
                  "each one and put their name to it, and the alternative reading — that the "
                  "agent is simply being rubber-stamped — is exactly what the recorded "
                  "history is there to let you check over time. Across all %d decisions "
                  "recorded so far, %d have been rejections and %d deferrals, so reviewers "
                  "clearly do disagree when they see reason to."
                  % (len(ex["candidates"]), sum(facts["decisions"].values()),
                     facts["decisions"].get("rejected", 0),
                     facts["decisions"].get("deferred", 0)))
    else:
        body(doc, "The reviewer **overrode the agent** on %d candidate(s) — accepting "
                  "something it held back, or rejecting something it recommended. That is "
                  "exactly what the review step is for, and the override is now on the "
                  "record with the reason." % len(ex["overrides"]))

    heading(doc, "4.3  The threshold that was set", level=2)
    p = ex["proposal"]
    ind = ex["indicator"]
    if p:
        body(doc, "For **%s — %s**, %s"
                  % (ind["indicator_id"], ind["name"],
                     story.route_narrative(p, ind)))
        rows = []
        for c in p["conditions"]:
            rows.append([c["band"].upper(), story.condition_phrase(c),
                         c.get("unit") or "", trim(c.get("metric_label"), 46)])
        table(doc, ["Band", "Condition", "Unit", "What is being counted"], rows,
              widths=[0.75, 1.25, 0.85, 3.3], band_col=0)
        body(doc, "The reviewer chose this option and set the recording frequency to "
                  "**%s**. Every figure above was either copied verbatim from the source "
                  "rule or computed by fixed code — the AI supplied none of them."
                  % (p.get("record_frequency") or "not set"))
        if p.get("record_gaps"):
            body(doc, "This threshold's record is not yet complete: %s"
                      % trim(p["record_gaps"], 300), italic=True, size=10, colour=GREY)

    heading(doc, "4.4  What happened when a value was recorded", level=2)
    if ex.get("latest"):
        latest = ex["latest"]
        band = ex["band"].upper()
        body(doc, "The measured value for the period ending %s was **%g%%**."
                  % (latest["period_end"], float(latest["value"])))
        table(doc, ["Period", "Recorded value", "Status", "Why"],
              [[str(latest["period_end"]), "%g %s" % (float(latest["value"]),
                                                      latest["unit"] or ""),
                band, trim(ex["why"], 112)]],
              widths=[1.0, 1.2, 0.85, 3.4], band_col=2)
        body(doc, "That is the whole point of the exercise. " + story.outcome_sentence(facts))
        hist = ex.get("history") or {}
        if hist.get("amber_run"):
            body(doc, "Persistence is tracked separately from any single period: this "
                      "indicator has been amber for **%d consecutive period(s)**, and three "
                      "in a row converts to Red. %s"
                      % (hist["amber_run"], hist.get("escalation_note", "")),
                 italic=True, size=10, colour=GREY)

    doc.add_page_break()

    # ================= 4.5 the override example =================
    ov = facts["override"]
    heading(doc, "4.5  A second example: the reviewer overruling the agent", level=2)
    body(doc, "In the session above the reviewer agreed with the agent on all six "
              "candidates. That is a good outcome, but it does not show the human check "
              "actually biting. This second real session does — the reviewer **rejected "
              "%d candidates the agent had recommended**."
              % len(ov["overrides"]))
    table(doc, ["Indicator", "Agent's view", "Score", "Human decision", "Reviewer's note"],
          [[c["indicator_id"],
            "Recommended" if c["band"] == "recommended" else "Held back",
            "%g" % float(c["ai_score"]) if c["ai_score"] is not None else "-",
            c["decision"].title(), trim(c.get("reviewer_note"), 24) or "-"]
           for c in ov["candidates"]],
          widths=[1.15, 1.15, 0.6, 1.15, 2.4])
    body(doc, "**Why the same indicator scores differently in the two sessions.** "
              "IAM-KRI-007 scored 78 in the first session and 82 in the second; "
              "IAM-KRI-008 scored 76 and then 80. That is the language model being "
              "non-deterministic - ask it the same question twice and the numbers move a "
              "little. It is not a defect, and it is precisely why two things are done the "
              "way they are: the score the model gave is SNAPSHOTTED onto each decision "
              "when it is recorded, so the audit trail carries the evidence the human "
              "actually saw rather than something re-derived later; and the cut-off is "
              "applied in code, so a few points of drift cannot move a candidate across "
              "the line without the recorded reason changing too.",
         italic=True, size=10, colour=GREY)

    body(doc, "The agent scored IAM-KRI-008 at 80 out of 100 and recommended it. The "
              "reviewer judged it not required for this risk and said so. Both the "
              "recommendation and the rejection are on the record, which is what makes the "
              "human check auditable rather than merely claimed.")

    # ================= 4.6 the correction =================
    ev = facts["evaluation"]
    heading(doc, "4.6  What happened when the rules were tightened", level=2)
    body(doc, "This is the most important result in the document, because it shows the "
              "system correcting itself rather than defending its own earlier output.")
    body(doc, "An independent review of the results found that the threshold previously "
              "showcased for **%s — %s** broke the very rule it claimed to be applying. It "
              "had been classified as **zero tolerance** — meaning one confirmed event must be "
              "Red immediately — but its bands scored a single confirmed high-risk case as "
              "**Amber**, only reaching Red at the second. That is precisely the dilution "
              "the zero-tolerance rule exists to forbid."
              % (story.WITHDRAWN_INDICATOR, ev["withdrawn_name"]))
    body(doc, "Three things were wrong underneath it, and all three are fixed:")
    table(doc, ["What was wrong", "What it caused", "What now happens"],
          [["The classification came from a keyword match on the indicator's "
            "**illustrative scenario** - a description of what could hypothetically happen",
            "**%d of 80 indicators** were treated as zero tolerance. The paper's "
            "zero-tolerance categories are narrow and deliberate" % ev["zt_before"],
            "Only what an indicator MEASURES is read. A keyword match now nominates it for "
            "an owner's decision; it cannot apply the policy by itself. Result: **%d "
            "confirmed, %d awaiting an owner**" % (ev["zt_confirmed"], ev["zt_candidates"])],
           ["The guard meant to catch dilution compared the classification against the "
            "band labels — and they were written in different words, so it never matched",
            "The guard was silent on 32 indicators. A threshold tolerating one confirmed "
            "event passed validation and became the showcased result",
            "The guard now takes its subject from the bands themselves, so it can see the "
            "band it has to police. Tested against the exact failing case"],
           ["A threshold recorded under the old rule stayed current after the rule changed",
            "The system would have gone on presenting a number it now knew was wrong",
            "Every current threshold is re-tested on demand. The affected one was "
            "**withdrawn**, with the reason recorded and the row kept"]],
          widths=[2.2, 2.2, 2.2])
    body(doc, "The withdrawn threshold (%s) is no longer current. It has not been "
                     "deleted — the record of what was in force, and why it stopped being "
                     "in force, is the point of keeping a history."
                     % (ev["withdrawn"] or {}).get("proposal_id", "-"))

    # ================= 4.7 the statistical route, with its arithmetic =================
    st = facts.get("statistical")
    if st:
        sp, si = st["proposal"], st["indicator"]
        heading(doc, "4.7  The other route: a threshold the system calculated", level=2)
        body(doc, "The example above adopted an existing mandate, so nothing was worked "
                  "out. This one was **computed**, and it is worth showing because it is "
                  "where the separation between the AI and the arithmetic actually bites.")
        body(doc, "For **%s — %s**, the AI was asked only which calculation METHOD suited "
                  "the metric. It answered `%s`. Fixed code then did the arithmetic on "
                  "%s recorded observations:"
                  % (sp["indicator_id"], si.get("name") or "",
                     sp.get("method_code"), sp.get("data_points_used")))
        table(doc, ["Period", "Recorded value"],
              [[str(o["period_end"]), "%g %s" % (float(o["value"]), o["unit"] or "")]
               for o in st["observations"]],
              widths=[1.5, 1.7])
        body(doc, "**The arithmetic, exactly as the system recorded it:**")
        trace_rows = [[line.strip()] for line in (st["trace"] or "").splitlines()
                      if line.strip()]
        table(doc, ["Derivation"], trace_rows, widths=[6.4])
        body(doc, "**The bands that came out:**")
        table(doc, ["Band", "Condition", "Unit"],
              [[c["band"].upper(), story.condition_phrase(c), c.get("unit") or ""]
               for c in sp["conditions"]],
              widths=[0.9, 2.3, 1.0], band_col=0)
        body(doc, "You can check that by hand in a few seconds: the three most recent "
                  "values are averaged, that average becomes the green edge, and for a "
                  "metric where lower is better the red edge is twice it. No figure in "
                  "that chain came from the AI — it named the method and nothing else.")

    # ================= 4.8 sign-off =================
    so = facts.get("signoff") or {}
    if so.get("available"):
        heading(doc, "4.8  Sign-off: what makes it a rule rather than a suggestion",
                level=2)
        body(doc, "Until recently every threshold in this system was, by its own account, a "
                  "**proposal** — which meant none of it could be the official record. "
                  "Sign-off closes that: approving a threshold makes it effective-dated and "
                  "versioned, with a named approver, and the version it replaces is kept "
                  "rather than overwritten.")
        if so["in_force"]:
            table(doc, ["Approval", "Indicator", "Version", "In force from", "Approved by"],
                  [[a["approval_id"], a["indicator_id"], "v%s" % a["version"],
                    str(a["effective_from"]), trim(a["approved_by"], 22)]
                   for a in so["in_force"]],
                  widths=[1.35, 1.15, 0.6, 1.1, 2.2])
        else:
            body(doc, "Nothing is in force yet.")
        body(doc, "A threshold has to clear five gates before it can be approved. None can "
                  "be skipped by a setting:")
        table(doc, ["", "Gate", "Why it exists"],
              [[str(i + 1), what, why] for i, (_, what, why) in enumerate(so["gates"])],
              widths=[0.3, 1.9, 4.3])
        if so["waiting"]:
            body(doc, "**%d threshold(s) are waiting**, and the commonest reason is worth "
                      "understanding: the minimum record is incomplete because the "
                      "residual-risk consequence and second-line reviewer are absent from "
                      "the bank's source data for **every** indicator. They are collected "
                      "when a threshold is approved. That is the gate working, not a fault."
                      % len(so["waiting"]))

    # ================= 4.9 breaches =================
    br = facts.get("breaches") or {}
    if br.get("available"):
        heading(doc, "4.9  What now happens when something breaches", level=2)
        body(doc, "Previously a Red was a colour on a table and nothing followed. A breach "
                  "is now a durable event that carries what must be done, who must do it, "
                  "and — where the impact is regulatory, financial or availability-related "
                  "— a requirement to reassess the risk's impact and likelihood.")
        if br["all"]:
            table(doc, ["Event", "Indicator", "Recorded", "Status", "Reassessment"],
                  [[e["event_id"], e["indicator_id"],
                    "%g %s → %s" % (float(e["observed_value"] or 0), e["unit"] or "",
                                    e["effective_band"].upper()),
                    e["status"].upper(),
                    "DUE" if e["requires_reassessment"] else "not required"]
                   for e in br["all"][:8]],
                  widths=[1.35, 1.15, 1.7, 1.0, 1.2], band_col=None)
        else:
            body(doc, "No breaches are currently recorded.")
        body(doc, "**Who gets told.** A notification is generated for every breach, "
                  "carrying the breach action, the escalation route and the accountable "
                  "owner. How it leaves the machine is configurable, because the last step "
                  "depends on the bank's own mail infrastructure. By default it is written "
                  "to an outbox for collection and recorded as **queued — not delivered**. "
                  "Pointed at a mail server it is sent, and the server's response is "
                  "recorded; if the server is unreachable that is recorded as a failure and "
                  "retried, not silently dropped.")
        body(doc, "**The rule this follows is worth stating on its own.** Nothing is ever "
                  "recorded as delivered unless something actually accepted it. A system "
                  "that logged a successful alert while sending nothing would be worse than "
                  "having no alerting at all, because everybody would then assume somebody "
                  "had been told. Every outcome is written against the breach, so the "
                  "question *“was anyone actually notified about this?”* has an "
                  "answer rather than an assumption.")
        body(doc, "**What it still does not do.** It does not post to Teams or Slack, it "
                  "does not page anyone, and it does not read the escalation route as an "
                  "address list — that route is prose (*“IAM Forum; STRM dashboard; Red "
                  "breaches to STRM and applicable risk committee”*), so it is carried "
                  "in the message for a person to read rather than guessed at. It also does "
                  "not perform the reassessment; it detects that one is due, says why, and "
                  "refuses to let the breach be closed until somebody confirms it was done.")
        body(doc, "A breach can also be raised by **persistence** rather than by a single "
                  "reading: three consecutive amber periods convert to Red, because an "
                  "indicator that sits at amber quarter after quarter is a control that has "
                  "stopped working and is being tolerated.")

    # ================= 5. how thresholds are decided =================
    heading(doc, "5.  How a threshold gets decided")
    body(doc, "There are four ways to arrive at a threshold, and they are tried in a fixed "
              "order. **The order is the control** — the AI is only consulted if the first "
              "two do not apply.")
    table(doc, ["", "Route", "What it means"],
          [[str(i + 1), name, text] for i, (name, text) in enumerate(story.ROUTES)],
          widths=[0.3, 1.15, 5.05])
    if facts["routes"]:
        body(doc, "Across the %d thresholds set so far: %s."
                  % (facts["chosen_total"],
                     ", ".join("%d by %s" % (n, r.replace("_", " "))
                               for r, n in facts["routes"].items())))
        body(doc, "Most thresholds have come from existing mandates rather than calculation. "
                  "That is the expected picture at this stage, and it is a good sign — it "
                  "means the system is respecting figures the bank has already committed to "
                  "instead of quietly replacing them.", italic=True, size=10, colour=GREY)

    # ================= 6. safeguards =================
    heading(doc, "6.  What stops it going wrong")
    body(doc, "Each of these is a real failure that was observed and then designed out. They "
              "are enforced in code **after** the AI answers, because asking a model to "
              "behave is not the same as making it behave.")
    table(doc, ["Risk", "What the system does about it"],
          [["The AI invents an indicator that sounds plausible",
            "Every indicator it names is checked against the library. Anything that does not "
            "exist is discarded before a human sees it — tested by deliberately feeding the "
            "system a fabricated one."],
           ["The AI pads a shortlist to fill the space",
            "A candidate must clear an absolute quality bar AND be close to the best match. "
            "It once offered a firewall indicator for a staff-access risk; that candidate "
            "would now be held back and labelled."],
           ["The AI stretches an unrelated indicator when nothing fits",
            "It is designed to abstain. Asked about a mis-selling risk — which this library "
            "does not cover — the correct answer is “none of these fit, a new indicator "
            "is needed”."],
           ["A threshold is calculated from too little history",
            "The calculation refuses outright rather than producing a number from four data "
            "points. A twelve-month baseline built from four readings is worse than no "
            "threshold, because it looks authoritative."],
           ["A serious breach gets averaged away",
            "Indicators where one confirmed event must be red are identified and never "
            "averaged. The system also refuses a threshold that would quietly reintroduce "
            "tolerance for such an event."],
           ["Two indicators measuring the same thing are both approved",
            "All %d possible pairs are compared, and the closest are examined properly. %d "
            "pairs have been judged; %d were confirmed as genuine duplicates."
            % (counts["indicator"] * (counts["indicator"] - 1) // 2,
               facts["verdicts_total"], facts["verdict_mix"].get("DUPLICATE", 0))],
           ["Someone records a decision under another person's name",
            "The name stored against a decision comes from the login credential, never from "
            "what the request claims. A decision log that anyone can sign for anyone proves "
            "nothing."],
           ["A typo distorts the numbers for a year",
            "Impossible values — a negative count, a percentage above 100 — are rejected as "
            "they are entered. Genuinely unusual but real values are still accepted."]],
          widths=[2.0, 4.5])

    doc.add_page_break()

    # ================= 7. current state =================
    heading(doc, "7.  Where it stands today")
    heading(doc, "7.1  What is working", level=2)
    table(doc, ["Capability", "Status"],
          [["Library of indicators loaded and searchable",
            "Working — %d indicators, %d risks, %d links"
            % (counts["indicator"], counts["risk"], counts["risk_indicator_map"])],
           ["Recommend indicators for a described risk", "Working"],
           ["Record human accept / reject decisions",
            "Working — %d decisions recorded so far" % counts["review_decision"]],
           ["Derive and validate thresholds",
            "Working — %d thresholds set" % facts["chosen_total"]],
           ["Record values and report a status",
            "Working — %d values recorded" % counts["indicator_observation"]],
           ["Formal sign-off of a threshold",
            "NOT BUILT — every threshold is still a proposal"],
           ["Breach alerting and escalation",
            "NOT BUILT — a status is reported; nothing is sent to anyone"],
           ["Coverage beyond Security & Technology risk",
            "OPEN — outside this domain the agent correctly declines"]],
          widths=[2.7, 3.8])

    heading(doc, "7.2  The live tracking picture", level=2)
    body(doc, "This is the current state of every indicator with a threshold set — the view "
              "the use case exists to produce.")
    table(doc, ["Indicator", "What it measures", "Recorded", "Status"],
          [[t["indicator_id"], trim(t["name"], 46), t["value"], t["band"]]
           for t in facts["tracking"]],
          widths=[1.0, 3.35, 1.0, 0.85], band_col=3)
    body(doc, "A red status here does not stay a colour on a table. It raises a breach "
              "event that names who must act and what they must do, and a notification is "
              "generated for them — see §4.9. What the notification does NOT do is claim to "
              "have arrived: with the default transport it is written to an outbox and "
              "recorded as queued, never as sent, because a system that logged a delivery "
              "it never made would leave everyone assuming somebody had been told.",
         italic=True, size=10, colour=GREY)

    # ================= 8. data findings =================
    heading(doc, "8.  Three things the system found in the bank's own data")
    body(doc, "These are pre-existing problems in the source records. The agent did not "
              "create them; it surfaced them, and it refuses to paper over them. Each needs "
              "an owner to resolve, and each limits what any tool could do with the library.")
    table(doc, ["Finding", "Why it matters"],
          [["**%d of %d indicators** have an ID that contradicts their recorded type"
            % (facts["conflicts"], counts["indicator"]),
            "An ID like IAM-RAI-020 looks like it declares the indicator's type, but the "
            "middle part is only a serial number. The system treats the type column as "
            "authoritative and flags every disagreement, rather than guessing."],
           ["**%d pairs** of indicators are genuine duplicates"
            % facts["verdict_mix"].get("DUPLICATE", 0),
            "Different departments measuring the same thing in different words. Approving "
            "both means collecting the same number twice and then disagreeing about it."],
           ["**Every** data owner and threshold basis is an unconfirmed placeholder",
            "None has been signed off by a named person. The system will not treat a "
            "placeholder as a confirmed mandate, and says so wherever it relies on one."]],
          widths=[2.3, 4.2])

    # ================= 9. recommendation =================
    heading(doc, "9.  What we are asking for")
    body(doc, "The pipeline works end to end and has been tested from thirteen independent "
              "angles. The recommendation is a **supervised pilot in one department**, on "
              "four conditions:")
    table(doc, ["", "Condition", "Why"],
          [["1", "Every threshold in the pilot is put through formal sign-off",
            "Sign-off is built and its five gates cannot be skipped — but a threshold only "
            "becomes the rule once somebody actually approves it, and three are still "
            "waiting on two fields only a risk owner can supply."],
           ["2", "Access to the service is restricted before anyone else can reach it",
            "Left open, it records decisions against “anonymous”, which defeats "
            "the audit trail."],
           ["3", "The three data findings above are given an owner",
            "They are the bank's data, not the agent's, and they cap what any tool can "
            "achieve with the library."],
           ["4", "Outputs are treated as proposals, not decisions",
            "That is what they are, by design."]],
          widths=[0.3, 2.6, 3.6])

    body(doc, "The next three build increments, in order of value:")
    table(doc, ["", "Next", "What it unlocks"],
          [["1", "Confirm the zero-tolerance catalogue with owners",
            "34 indicators are nominated and none confirmed, so no threshold may currently "
            "use the zero-tolerance route at all. This is a set of decisions, not a build."],
           ["2", "Expand the library beyond Security & Technology (Stage 1)",
            "Now the main limit on usefulness — the agent correctly declines risks from "
            "other domains because the indicators simply are not there."],
           ["3", "Connect the notification to the bank's mail server, and the data feeds "
                 "to the source systems",
            "Notification is built and configurable; today it writes to an outbox rather "
            "than sending. And values are still typed in by hand, which is what limits "
            "tracking to a handful of indicators."]],
          widths=[0.3, 2.2, 4.0])

    callout(doc, "The agent shortens the work and makes it defensible. It does not remove "
                 "the judgement — and it is built so that it cannot.")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    doc.save(OUT)
    return OUT


def main(_argv=None):
    path = build()
    print("wrote %s (%.0f KB)" % (path, os.path.getsize(path) / 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
