"""The four diagrams, drawn as vector graphics.

One function per mermaid block in Docs/IMPLEMENTATION.md, in document order. Each returns
a Diagram flowable sized to the content width, so they cannot be clipped or dropped the way
an unrendered mermaid block silently is.
"""
from __future__ import annotations

from reportlab.lib.units import mm

from reports.pdf_theme import (AMBER, CONTENT_W, Diagram, GREEN, GREY, MID_BLUE, NAVY,
                               PALE_BLUE, RED, WHITE)

W = CONTENT_W


# ============================================================ 1. architecture
def architecture() -> Diagram:
    """Layout note: every band reserves LABEL_H at its top for its own caption, and each
    row's height is derived rather than hand-placed. An earlier hand-placed version put
    boxes over the band labels and left a third of the canvas empty."""
    LABEL_H = 13          # clearance inside a band for its label baseline
    PAD = 5               # inner padding
    GUT = 6               # gutter between boxes
    # sized to the content: 3 bands + 2 connector gaps + the database row + the write bar.
    # Overstating this leaves a band of white between the diagram and its caption.
    h = 200

    def draw(c):
        y = h                                  # running cursor, top-down

        # ---- entry points -------------------------------------------------
        box_h = 15
        band_h = LABEL_H + box_h + PAD
        y -= band_h
        c.band(0, y, W, band_h, "ENTRY POINTS")
        half = (W - 2 * PAD - GUT) / 2
        c.box(PAD, y + PAD, half, box_h,
              "main.py / flow.py|guided terminal session", bold=True, size=7.2)
        c.box(PAD + half + GUT, y + PAD, half, box_h,
              "api/ (FastAPI)|18 REST operations", bold=True, size=7.2)
        entry_bottom = y + PAD

        # ---- stages (directly below, so the arrows are short) --------------
        y -= 15
        c.label(W / 2, y + 5, "both call the same stage modules - one code path",
                size=6.2, colour=GREY, centred=True)
        c.arrow(W / 4, entry_bottom, W / 4, y - 1)
        c.arrow(3 * W / 4, entry_bottom, 3 * W / 4, y - 1)

        box_h = 21
        band_h = LABEL_H + box_h + PAD
        y -= band_h
        c.band(0, y, W, band_h, "STAGE MODULES  -  where the logic lives")
        specs = [("stage0_data/", "Excel -> MySQL"),
                 ("stage2_search/", "search - dq dedupe"),
                 ("stage3_review/", "review - store"),
                 ("stage4_thresholds/", "binding - calculator recommend - validate"),
                 ("stage6_tracking/", "store - evaluate")]
        sw = (W - 2 * PAD - 4 * GUT) / 5
        for i, (name, sub) in enumerate(specs):
            c.box(PAD + i * (sw + GUT), y + PAD, sw, box_h, f"{name}|{sub}", size=6.2,
                  fill=WHITE)
        stage_bottom = y + PAD

        # ---- core ---------------------------------------------------------
        y -= 14
        c.label(W / 2, y + 4, "stages depend INWARD on core - never on each other",
                size=6.2, colour=GREY, centred=True)
        c.arrow(W / 2, stage_bottom, W / 2, y - 1)

        box_h = 20            # taller: db.py carries two lines of text
        band_h = LABEL_H + box_h + PAD
        y -= band_h
        c.band(0, y, W, band_h, "core/  -  shared plumbing; no stage owns it")
        cw = (W - 2 * PAD - 3 * GUT) / 4
        for i, (name, sub) in enumerate([
                ("config.py", "typed settings from .env"),
                ("db.py", "READ-ONLY - all SELECT"),
                ("llm.py", "the only provider call"),
                ("textsim.py", "IDF similarity, no deps")]):
            c.box(PAD + i * (cw + GUT), y + PAD, cw, box_h, f"{name}|{sub}", size=6.2)
        core_bottom = y            # the BAND's bottom edge, not the box's

        # ---- database + reports -------------------------------------------
        # y must be decremented by the gap PLUS the row height, or the row is drawn
        # overlapping the band above it
        row_h = 19
        y -= 14 + row_h
        db_w = 118
        c.cylinder(PAD, y, db_w, row_h, "MySQL  kri_system|15 tables")
        c.arrow(W / 4, core_bottom, PAD + db_w / 2, y + row_h)
        c.box(W - PAD - 100, y + 1, 100, row_h - 2, "reports/|Excel + PDF deliverables",
              size=6.4, fill=WHITE)
        c.arrow(3 * W / 4, core_bottom, W - PAD - 50, y + row_h - 1)

        # ---- the write rule ------------------------------------------------
        bar_h = 17
        y -= 13 + bar_h
        c.box(PAD, y, W - 2 * PAD, bar_h,
              "WRITE SURFACE: only stage3_review/store.py, stage4_thresholds/store.py and "
              "stage6_tracking/store.py write - each to its own stage's tables. "
              "core/db.py is read-only.",
              fill=NAVY, text_colour=WHITE, size=6.5, bold=True)

    return Diagram(draw, W, h,
                   "Figure 1 - Two interfaces over one core. Imports point only inward, "
                   "so a new stage cannot tangle the existing ones.")


# ============================================================ 2. the pipeline
def pipeline() -> Diagram:
    BH, GAP = 13, 4.6         # box height, gap between boxes
    # The label is drawn on its BASELINE and the box hangs below by (CLEAR - BH), so the
    # clearance must exceed the box height or the box's top edge strikes through the text.
    LABEL_CLEAR = BH + 5
    # 4 group labels + 22 boxes + the closing bar, sized so the caption sits just below
    h = 4 * LABEL_CLEAR + 22 * (BH + GAP) + 26 + 14

    def draw(c):
        y = h - 10
        bw, bh, gap = W - 8, BH, GAP

        def step(num, text, y_pos, *, fill=PALE_BLUE, stroke=MID_BLUE, bold=False):
            c.box(4, y_pos, bw, bh, f"{num}  {text}", fill=fill, stroke=stroke,
                  size=6.7, bold=bold)
            return y_pos - (bh + gap)

        def group_label(text, y_pos, colour):
            """Label sits ABOVE the first box, with clearance. Drawing it at y+4 and then
            only stepping down 9 put it behind the box."""
            c.label(4, y_pos, text, size=7, colour=colour, bold=True)
            return y_pos - LABEL_CLEAR

        # --- model ranking -------------------------------------------------
        y = group_label("THE MODEL RANKS  (steps 1-5)", y, NAVY)
        for num, text in [
                ("1", "A risk arrives - plain English, or an existing Risk ID"),
                ("2", "Resolve it: a Risk ID pulls the risk plus already-linked indicators"),
                ("3", "Read all 80 indicators from the library (read-only)"),
                ("4", "Build the prompt: risk + catalogue + 5 criteria + scoring rubric + "
                      "'abstain if nothing fits'"),
                ("5", "The model ranks and returns strict JSON")]:
            y = step(num, text, y)

        # --- guards --------------------------------------------------------
        y -= 4
        y = group_label("GUARDS - APPLIED IN CODE, AFTER THE MODEL REPLIES  (steps 6-11)",
                        y, RED)
        guard_top = y + bh
        for num, text in [
                ("6", "Drop invented ids: anything not in the database is discarded"),
                ("7", "Re-read the facts: name, type, threshold and owner come from the database"),
                ("8", "Flag id/type conflicts - 43 of 80 indicators are affected"),
                ("9", "THE QUALITY BAR: score >= 70 AND within 20 points of the top candidate"),
                ("10", "Nothing clears the bar? ABSTAIN and say what a new indicator must measure"),
                ("11", "Duplicate / overlap warning, reusing verdicts already adjudicated")]:
            y = step(num, text, y, fill=WHITE, stroke=RED)
        c.line(1.5, guard_top, 1.5, y + bh + gap, colour=RED, width=1.6)

        # --- human ---------------------------------------------------------
        y -= 4
        y = group_label("THE HUMAN CHECK  (steps 12-16)", y, GREEN)
        human_top = y + bh
        for num, text in [
                ("12", "Two bands shown: RECOMMENDED and HELD BACK, with warnings inline"),
                ("13", "Full detail on request - placeholders stamped ** UNCONFIRMED **"),
                ("14", "The human accepts / rejects / defers each candidate"),
                ("15", "Saved with a SNAPSHOT of what the model said: score, band, rank, rationale"),
                ("16", "Accepted indicators become the threshold queue")]:
            y = step(num, text, y, fill=WHITE, stroke=GREEN)
        c.line(1.5, human_top, 1.5, y + bh + gap, colour=GREEN, width=1.6)

        # --- thresholds ----------------------------------------------------
        y -= 4
        y = group_label("THRESHOLD DERIVATION  (steps 17-22)", y, NAVY)
        for num, text in [
                ("17", "Already mandated by regulation / appetite / policy / SLA? "
                       "Adopt VERBATIM - the model is never asked"),
                ("18", "Zero tolerance? Red on the first event, never averaged"),
                ("19", "Otherwise the model names a METHOD from a closed list. No numbers."),
                ("20", "The deterministic engine computes the bands and emits a trace"),
                ("21", "VALIDATE: 8 checks, including zero-tolerance dilution"),
                ("22", "The human chooses an option and sets a recording frequency")]:
            y = step(num, text, y)

        y -= 2
        c.box(4, y - 3, bw, bh + 2,
              "Record measured values  ->  GREEN / AMBER / RED   "
              "(informational only - nothing is signed off)",
              fill=NAVY, text_colour=WHITE, bold=True, size=6.9)

    return Diagram(draw, W, h,
                   "Figure 2 - The 22 steps in execution order. The model is trusted for "
                   "judgement; restraint is enforced in code afterwards.")


# ============================================================ 3. schema
def schema() -> Diagram:
    """Three equal columns with computed heights.

    The hand-placed version overlapped its band labels, let the explanatory text spill out
    below the bands, ran the third label off the page edge, and left half the canvas empty.
    Here each column declares its boxes and its notes, and the band is sized to hold both.
    """
    LABEL_H = 13
    PAD = 9               # the last note line was clipped by the band's bottom edge at 5
    BOX_H, BOX_GAP = 12, 2.5
    NOTE_H = 7.4

    groups = [
        ("A.  LIBRARY  (Stage 0)",
         [("indicator", "80 rows, 25 cols", True),
          ("threshold_rule", "327 - ONE ROW PER CONDITION", True),
          ("risk", "201", False),
          ("taxonomy", "207", False),
          ("risk_indicator_map", "251", False),
          ("+ 5 child tables", "departments, controls, themes", False)],
         ["Written ONLY by the Stage 0 loader.",
          "The agent reads these and never writes."]),
        ("B.  HUMAN CHECK  (Stage 3)",
         [("review_session", "one per review", True),
          ("review_decision", "one per candidate ruled on", True)],
         ["Each decision carries an AI SNAPSHOT:",
          "band, rank, score, rationale.",
          "",
          "Duplicated on purpose - the model is",
          "not deterministic, so an audit trail",
          "must carry its own evidence."]),
        ("C.  THRESHOLDS + TRACKING  (Stages 4, 6)",
         [("threshold_proposal", "27 cols", True),
          ("threshold_proposal_condition", "the bands", True),
          ("indicator_observation", "starts EMPTY", True)],
         ["Conditions stored ONE ROW EACH,",
          "mirroring threshold_rule - a flat",
          "green/amber/red triple would delete",
          "the privileged carve-outs.",
          "",
          "Nothing invents a measurement."]),
    ]

    col_h = max(LABEL_H + len(b) * (BOX_H + BOX_GAP) + len(n) * NOTE_H + PAD
                for _, b, n in groups)
    BAR_H = 17
    h = col_h + 10 + BAR_H + 22

    def draw(c):
        col_w = (W - 2 * 8) / 3
        top = h - 2
        for i, (title, boxes, notes) in enumerate(groups):
            x = i * (col_w + 8)
            y = top - col_h
            c.band(x, y, col_w, col_h, title)
            by = y + col_h - LABEL_H - BOX_H
            for name, detail, strong in boxes:
                c.box(x + PAD, by, col_w - 2 * PAD, BOX_H,
                      f"{name}  {detail}" if detail else name,
                      fill=PALE_BLUE if strong else WHITE, size=6.1, bold=strong)
                by -= BOX_H + BOX_GAP
            ny = by - 1
            for note in notes:
                if note:
                    c.label(x + PAD + 1, ny, note, size=6, colour=GREY)
                ny -= NOTE_H

        y = top - col_h - 10 - BAR_H
        c.box(0, y, W, BAR_H,
              "WRITE SURFACE:   stage3_review/store.py -> review_*      "
              "stage4_thresholds/store.py -> threshold_*      "
              "stage6_tracking/store.py -> indicator_observation",
              fill=NAVY, text_colour=WHITE, size=6.4, bold=True)

        c.label(0, y - 10,
                "HAZARD: 01_schema.sql sets FOREIGN_KEY_CHECKS = 0 and drops `indicator`, "
                "which review_decision and threshold_proposal reference. A rebuild is",
                size=6.2, colour=RED)
        c.label(0, y - 17.5,
                "therefore gated behind an explicit flag and a typed confirmation, and it "
                "counts what is at risk first.", size=6.2, colour=RED)

    return Diagram(draw, W, h,
                   "Figure 3 - 15 tables in three groups. Only three modules write, each "
                   "confined to its own stage.")


# ============================================================ 4. threshold routes
def threshold_routes() -> Diagram:
    """Row layout rather than a diamond flowchart.

    The diamond version overlapped its own outcome boxes and overflowed their text at this
    page width - decision shapes need horizontal room the A4 content column does not have.
    One row per route reads the same and cannot collide.
    """
    ROW_H, GAP = 27, 7
    BAR_H = 17
    h = 18 + GAP + 4 * (ROW_H + GAP) + 2 * (BAR_H + GAP) + 20

    def draw(c):
        y = h - 18
        left_w = W * 0.53
        right_w = W - left_w - 14
        right_x = left_w + 14

        c.box(0, y, W, 18, "AN ACCEPTED INDICATOR  (a human chose it in Stage 3)",
              fill=NAVY, text_colour=WHITE, bold=True, size=7.2)

        def route(num, question, outcome, count, *, stroke=MID_BLUE, fill=PALE_BLUE):
            """The count goes INSIDE the outcome box as a third line. Drawn beside it with
            drawString (which is left-aligned) it ran off the right page edge."""
            nonlocal y
            y -= GAP + ROW_H
            c.box(0, y, left_w, ROW_H, f"{num}  {question}", fill=fill, stroke=stroke,
                  bold=True, size=6.8)
            c.arrow(left_w + 1, y + ROW_H / 2, right_x - 2, y + ROW_H / 2, colour=stroke)
            text = f"{outcome}|{count}" if count else outcome
            c.box(right_x, y, right_w, ROW_H, text, fill=fill, stroke=stroke,
                  bold=True, size=6.5)

        route("1.", "Is the figure ALREADY MANDATED? | regulation, Board appetite, "
                    "policy, or a contractual SLA",
              "ADOPT VERBATIM - the model is never asked", "35 of 80 indicators")
        route("2.", "If not - is this ZERO TOLERANCE? | confirmed fraud, data breach, "
                    "regulatory breach",
              "RED on the first event, never averaged", "30 of 80 indicators")
        route("3.", "If neither - the MODEL is asked | for a METHOD from a closed catalogue",
              "A method NAME only, never a number", "15 of 80 indicators",
              stroke=AMBER, fill=WHITE)
        route("4.", "The DETERMINISTIC ENGINE computes | the bands from that method",
              "Plain Python, plus a trace of every step", "", stroke=AMBER, fill=WHITE)

        y -= GAP + BAR_H
        c.box(0, y, W, BAR_H,
              "VALIDATE - 8 checks: band ordering per unit, percentages in range, thin "
              "data, and ZERO-TOLERANCE DILUTION",
              fill=WHITE, stroke=RED, bold=True, size=6.7)

        y -= GAP + BAR_H
        c.box(0, y, W, BAR_H,
              "THE HUMAN CHOOSES one option and sets a recording frequency   -   a FAIL is "
              "recorded as 'blocked' with its reason, never as a proposal",
              fill=NAVY, text_colour=WHITE, bold=True, size=6.7)

        c.label(0, y - 10,
                "The ORDER is the control: asking the model first would mean it had already "
                "suggested an approach for a figure the bank cannot change.", size=6.2,
                colour=GREY)

    return Diagram(draw, W, h,
                   "Figure 4 - Four routes, tried in this order. The model is consulted for "
                   "15 of 80 indicators, and produces a number for none.")


# document order, so the builder can substitute them for the mermaid blocks
IMPLEMENTATION_DIAGRAMS = [architecture, pipeline, schema, threshold_routes]
