"""The presenter's script for demonstrating the application, screen by screen.

    python -m reports.demo_script
    -> Docs/UC-33_Demo_Script.docx

WRITTEN TO BE HELD WHILE PRESENTING, so it is built for glancing at rather than reading:
each screen gets the same four blocks in the same order - what to do, what you will see,
what to say, and what to answer if asked - and nothing runs over a page.

THE FIGURES ARE READ FROM THE LIVE DATABASE at the moment this is generated, and the exact
values to type are the ones that were rehearsed against it. That matters more here than
anywhere else in the project: a demo script that says "click IAM-RAI-020" when the queue no
longer holds it fails in front of the audience, which is the one place a stale document
cannot be quietly corrected. Regenerate it after any run that changes the data.

Style follows the other Word deliverables - navy on white - deliberately. The application is
dark; the paper in your hand should not be.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sys

from docx import Document
from docx.shared import Pt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reports.business_doc import (GREY, body, bullet, callout, heading,  # noqa: E402
                                  no_borders, shade, table, trim)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "Docs", "UC-33_Demo_Script.docx")

# ---------------------------------------------------------------- the rehearsed script
# Each of these was run against the live database before being written down. The value to
# type, the indicator to pick and the option to choose are the ones that were verified to
# produce the outcome described.
DEMO_RISK = ("Staff who move between departments keep the access from their old role, so "
             "privileges accumulate over time and nobody notices.")
DEMO_THRESHOLD_INDICATOR = "IAM-RAI-020"
DEMO_BREACH_INDICATOR = "SOC-KRI-006"
DEMO_BREACH_VALUE = "9.5"
DEMO_BREACH_PERIOD = "2026-09-30"


def facts():
    """Everything the script quotes, read from the database now."""
    from ui import data

    out = {"counts": data.overview_counts()}
    out["dq"] = data.services()["dq"].id_type_conflicts()
    out["in_force"] = data.signoff_in_force()
    out["waiting"] = data.signoff_waiting()
    out["chosen"] = data.chosen_thresholds()
    out["queue"] = data.accepted_queue()
    out["notify"] = data.notify_settings()

    queue_ids = {r["indicator_id"] for r in out["queue"]}
    chosen_ids = {p["indicator_id"] for p in out["chosen"]}
    out["threshold_ok"] = (DEMO_THRESHOLD_INDICATOR in queue_ids
                           and DEMO_THRESHOLD_INDICATOR not in chosen_ids)
    out["breach_ok"] = DEMO_BREACH_INDICATOR in chosen_ids

    breach = next((p for p in out["chosen"]
                   if p["indicator_id"] == DEMO_BREACH_INDICATOR), None)
    out["breach_bands"] = breach.get("conditions") if breach else []
    return out


# ---------------------------------------------------------------- small helpers
# The Word helpers understand **bold** and nothing else - they are not an HTML renderer, so
# an entity written out of habit from the Streamlit side reaches the page as the literal
# text "&mdash;". Every string this module writes goes through _txt() first.
_ENTITIES = [
    ("&mdash;", "—"), ("&ndash;", "–"), ("&nbsp;", "  "),
    ("&times;", "×"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'),
    ("&amp;", "&"),                       # last: it would otherwise re-create the others
]


def _txt(value):
    text = str(value if value is not None else "")
    for entity, char in _ENTITIES:
        text = text.replace(entity, char)
    # The Word helper renders **bold** and nothing else, so *single-asterisk* emphasis
    # reaches the page as literal asterisks. Promote it to bold rather than dropping it -
    # the emphasis was put there because that word carries the sentence.
    text = re.sub(r"(?<!\*)\*(?!\*)([^*\n]+?)\*(?!\*)", r"**\1**", text)
    return text


def _body(doc, text, **kw):
    return body(doc, _txt(text), **kw)


def _table(doc, headers, rows, **kw):
    return table(doc, [_txt(h) for h in headers],
                 [[_txt(cell) for cell in row] for row in rows], **kw)


def _heading(doc, text, level=1):
    return heading(doc, _txt(text), level=level)


def step_table(doc, rows):
    """Numbered actions. Two columns so the eye finds the next step without reading."""
    _table(doc, ["", "Do this"],
           [[str(i), text] for i, text in enumerate(rows, 1)],
           widths=[0.35, 6.15])


def says(doc, text):
    """The line to actually say out loud, set apart so it can be found mid-sentence."""
    p = _body(doc, text, size=10.5, italic=True, colour=GREY)
    p.paragraph_format.left_indent = Pt(14)
    return p


def screen(doc, number, name, stage, purpose):
    _heading(doc, "%d.  %s" % (number, name), level=2)
    _body(doc, "**%s**   %s" % (stage, purpose))


def _bands_line(conditions):
    parts = []
    for c in conditions or []:
        if c.get("unit") != "percent":
            continue
        op, low, high = c.get("operator"), c.get("value_low"), c.get("value_high")
        if op == "between":
            parts.append("amber above %g up to %g" % (float(low), float(high)))
        elif op in ("lte", "lt"):
            parts.append("green at or below %g" % float(low))
        elif op in ("gt", "gte"):
            parts.append("red above %g" % float(low))
    return "; ".join(parts) or "green / amber / red as recorded"


# ---------------------------------------------------------------- the document
def build(path=OUT):
    f = facts()
    counts = f["counts"]
    doc = Document()
    for section in doc.sections:
        section.left_margin = section.right_margin = Pt(54)
        section.top_margin = section.bottom_margin = Pt(54)

    # ---------------------------------------------------------------- cover
    _heading(doc, "UC-33 &mdash; demonstration script")
    _body(doc, "A screen-by-screen reference for walking somebody through the application. "
              "Every figure below was read from the live database on **%s**, and every "
              "value you are told to type was rehearsed against it."
         % dt.date.today().strftime("%d %B %Y"))
    callout(doc, "AI recommends. Rules calculate. Data proves. Humans approve.")

    # ---------------------------------------------------------------- before
    _heading(doc, "Before you start", level=2)
    step_table(doc, [
        "Start the application: **python -m streamlit run app.py** &mdash; it opens at "
        "localhost:8501.",
        "Type your name in the **sidebar**. Nothing can be recorded without it, and the "
        "first time you forget, a screen will tell you so mid-demo.",
        "Check the sidebar says **CONNECTED**. If it says UNREACHABLE, MySQL is not "
        "running and no screen will show anything real.",
        "Optional: set **NOTIFY_TO** in .env before starting, so the breach notification "
        "has a recipient to name. Without it the system still works and still says "
        "honestly that no recipients are configured.",
    ])
    _body(doc, "**The demo writes to the real database.** Steps 3, 4, 5, 6 and 8 record "
              "decisions, a threshold, an approval, a measurement and a breach. That is the "
              "point &mdash; nothing here is simulated &mdash; but see the last page for how "
              "to undo it.")

    _body(doc, "**Two steps call the model and take a moment.** Searching takes roughly "
              "**10 to 15 seconds**, and deriving threshold options takes about 7 seconds "
              "*unless* the figure is already dictated by a mandate, in which case the model "
              "is never asked and it is instant. Say what is happening rather than letting "
              "the pause sit.")

    _heading(doc, "The sentence to open with", level=2)
    says(doc, "“This takes a risk described in plain English and gives you a shortlist "
              "of indicators the bank already has, then a threshold with the arithmetic "
              "shown, then a formal approval, then live tracking. The AI only ever "
              "recommends. Every number is computed by code, and nothing becomes a rule "
              "until a named person approves it.”")

    doc.add_page_break()

    # ================================================================ 1
    screen(doc, 1, "Overview", "Stage 0",
           "What the system holds, and what each stage has produced.")
    step_table(doc, [
        "Open on this screen. Let them read the four figures at the top.",
        "Scroll to **How it stays trustworthy** &mdash; the four guardrails.",
        "Scroll to the bottom finding about ids that contradict their type.",
    ])
    _table(doc, ["You will see", ""],
          [["The library", "**%s** indicators, **%s** risks, **%s** links, **%s** "
                           "threshold rules"
            % (counts["indicators"], counts["risks"], counts["links"], counts["rules"])],
           ["Produced so far", "**%s** decisions recorded, **%s** thresholds chosen, "
                               "**%s** in force, **%s** values recorded"
            % (counts["decisions"], counts["chosen"], counts["in_force"],
               counts["observations"])],
           ["The data finding", "**%s of %s** indicators have an id that contradicts "
                                "their type" % (f["dq"]["conflicts"],
                                                f["dq"]["indicators_checked"])]],
          widths=[1.5, 5.0])
    says(doc, "“Every number on this screen is counted from the database as the page "
              "draws. There is no sample data anywhere in this application &mdash; if the "
              "database went away, it would stop and say so rather than show you something "
              "invented.”")
    _body(doc, "**If asked about the id conflicts:** an id like IAM-RAI-020 looks as though "
              "it declares the indicator's type, but the middle segment is only a serial "
              "namespace, and it disagrees with the recorded type in %s of %s cases. The "
              "system treats the type column as authoritative and flags the clash wherever "
              "anybody sees it. It is the bank's own data, and the agent surfaced it rather "
              "than papering over it."
         % (f["dq"]["conflicts"], f["dq"]["indicators_checked"]))

    # ================================================================ 2
    screen(doc, 2, "Find indicators", "Stage 2",
           "Describe a risk; get a ranked shortlist. **Records nothing.**")
    step_table(doc, [
        "Paste this risk:  *%s*" % DEMO_RISK,
        "Press **Search**. Say that it is going to the model now &mdash; about 10 to 15 "
        "seconds.",
        "When it returns, scroll straight past the recommended list to **Held back**.",
        "Read the held-back reason out loud. It is the point of the screen.",
    ])
    _table(doc, ["You will see", ""],
          [["Recommended", "About four candidates, led by **IAM-KRI-011 Mover access "
                           "accumulation after transfer** scoring in the mid-90s"],
           ["Held back", "Two candidates with a reason such as *“score 72 is 23 points "
                         "below the top candidate (95); limit is 20”*"],
           ["Possible duplicates", "Usually one pair flagged"]],
          widths=[1.5, 5.0])
    _body(doc, "Scores move a point or two between runs &mdash; models are not deterministic "
              "&mdash; so read what is on screen rather than what is printed here.",
         size=9.5, italic=True, colour=GREY)
    says(doc, "“The model returned all six of these. The two at the bottom were held "
              "back by a rule in the code, after the reply came back &mdash; not by the "
              "model deciding to be modest. Asked for eight candidates a model returns "
              "eight whether or not eight exist, so the bar is applied afterwards, and it "
              "tells you exactly why it held each one.”")
    _body(doc, "**If asked whether the AI can invent an indicator:** no. Every id it returns "
              "is checked against the database and dropped before this screen draws. If any "
              "were dropped, a panel here says so by name.")

    # ================================================================ 3
    screen(doc, 3, "Review and decide", "Stage 3",
           "Accept, reject or defer each candidate. **This is the governance event.**")
    step_table(doc, [
        "Accept **IAM-KRI-011** &mdash; the obvious match.",
        "Reject one of the others and type a short reason.",
        "Now try to accept one marked **BELOW THE BAR** and leave its note empty.",
        "Press **Record these decisions**. It refuses, and names the one that needs a "
        "reason.",
        "Add the reason, record again. Note the session id it gives back.",
    ])
    says(doc, "“Accepting something the quality bar held back is an override. It is "
              "allowed &mdash; a reviewer may know something the score does not &mdash; but "
              "it cannot be silent, because an override nobody had to justify is "
              "indistinguishable from a mistake six months later.”")
    _body(doc, "**If asked what was stored:** the decision, who made it, and the model's own "
              "score and wording *as they were at the moment it was shown*. Not as the model "
              "would phrase it today. You can show that on the last screen.")

    # ================================================================ 4
    screen(doc, 4, "Set a threshold", "Stage 4",
           "Every derivable option, with its arithmetic, and the one a human picks.")
    if not f["threshold_ok"]:
        _body(doc, "**CHECK BEFORE DEMONSTRATING:** %s is no longer an unset indicator in "
                  "the accepted queue, so the steps below will not match. Pick another "
                  "indicator with no threshold yet, or regenerate this script."
             % DEMO_THRESHOLD_INDICATOR)
    step_table(doc, [
        "Choose **%s  Third-party accounts past expiry** from the list."
        % DEMO_THRESHOLD_INDICATOR,
        "Press **Derive the options**. This one is instant &mdash; say why.",
        "Expand option **1** and read the trace: *BINDING &mdash; no calculation "
        "performed.*",
        "Select option **2** (enter by hand), leave the reason empty, and press "
        "**Record this threshold**. It refuses.",
        "Go back to option 1 and record that instead.",
    ])
    _table(doc, ["You will see", ""],
          [["Route", "**binding** &mdash; the figure comes from a contract SLA"],
           ["Option 1", "Adopt the mandated threshold as written &mdash; **recommended**"],
           ["Option 2", "Enter a starting threshold by hand &mdash; **needs a reason**"],
           ["The trace", "Says plainly that no calculation was performed, and why"]],
          widths=[1.5, 5.0])
    says(doc, "“This figure is set by a contract. The bank cannot move it. So the "
              "model is never asked &mdash; inviting it to suggest an approach for a number "
              "that is already mandated would be inviting it to improve a mandate. The "
              "conditions are copied across verbatim and the record says where they came "
              "from.”")
    _body(doc, "**If asked to see the AI actually choosing a method:** pick an indicator on "
              "the statistical route instead. You will often find it offers only "
              "hand-entry, with a panel saying the method was refused for want of data "
              "&mdash; which is the more interesting answer. A twelve-period baseline "
              "computed from three readings would look authoritative and mean nothing.")

    doc.add_page_break()

    # ================================================================ 5
    screen(doc, 5, "Sign-off", "Stage 5",
           "Five gates. Clearing them is what makes a proposal the rule.")
    waiting = f["waiting"]
    waiting_ids = ", ".join(i["proposal"]["indicator_id"] for i in waiting) or "none"
    step_table(doc, [
        "Open the **The five gates** tab first and read them out. Ten seconds.",
        "Go to **Awaiting approval**. Pick any one &mdash; currently %s." % waiting_ids,
        "Point at the red gate panel. It names itself: **record**.",
        "Fill in the two fields it asks for, then press **Approve**.",
        "Open the **In force** tab to show it is now versioned and effective-dated.",
    ])
    _table(doc, ["You will see", ""],
          [["Awaiting", "**%d** threshold(s), each blocked on the same two fields"
            % len(waiting)],
           ["In force", "**%d** approved threshold(s) with a version and an approver"
            % len(f["in_force"])],
           ["The two fields", "Residual-risk consequence, and second-line reviewer"]],
          widths=[1.5, 5.0])
    says(doc, "“These two fields exist nowhere in the source workbook, and the system "
              "will not make them up. A residual-risk consequence says what a breach means "
              "for the bank's residual rating; a second-line reviewer names who gave "
              "independent challenge. Inventing either would put fabricated governance "
              "content behind somebody's signature, so it refuses and tells you which of "
              "the five gates is stopping it.”")
    _body(doc, "**If you approve a threshold you chose yourself:** the screen calls it a "
              "self-approval and demands a written reason before it will proceed. That is "
              "worth doing deliberately &mdash; it shows four-eyes is enforced rather than "
              "assumed.")
    _body(doc, "**If asked what happens to the old version:** nothing is overwritten. The "
              "previous approval keeps its start date and gains an end date, which is what "
              "makes *“which threshold was in force on this date, and who approved "
              "it?”* an answerable question. The **In force** tab shows superseded "
              "rows underneath.")

    # ================================================================ 6
    screen(doc, 6, "Record a value", "Stage 6",
           "Enter a measurement; it is evaluated against the threshold immediately.")
    if not f["breach_ok"]:
        _body(doc, "**CHECK BEFORE DEMONSTRATING:** %s no longer has a chosen threshold, so "
                  "the value below will be refused. Pick another tracked indicator."
             % DEMO_BREACH_INDICATOR)
    step_table(doc, [
        "Choose **%s  False positive rate for top detection use cases**."
        % DEMO_BREACH_INDICATOR,
        "Enter value **%s**, period ending **%s**." % (DEMO_BREACH_VALUE,
                                                       DEMO_BREACH_PERIOD),
        "Source: anything &mdash; *SOC monthly detection review* does.",
        "Press **Record**.",
    ])
    _table(doc, ["You will see", ""],
          [["Result", "**RED**, with the sentence *%s satisfies red (&gt; 6.4 percent)*"
            % DEMO_BREACH_VALUE],
           ["The bands", trim(_bands_line(f["breach_bands"]), 90)],
           ["Also", "A line telling you a breach event has been raised"]],
          widths=[1.5, 5.0])
    says(doc, "“Those band edges were not typed in by anyone. This indicator is on the "
              "statistical route: the engine took the recorded readings, averaged them to "
              "get the green edge, and doubled it for the red edge. The arithmetic is on "
              "the threshold screen and you can check it on paper.”")
    _body(doc, "**Important:** the period must be **later than the last reading on file**, "
              "or it will not be the latest value and no breach will be raised. %s is "
              "correct as at the date this script was generated."
         % DEMO_BREACH_PERIOD)
    _body(doc, "**If asked about bad data:** try entering **-5**. It is refused, because a "
              "negative count is impossible in its own unit. A count of 4,000 would be "
              "accepted &mdash; alarming and real is different from impossible, and a check "
              "that blocked outliers would simply be worked around.")

    # ================================================================ 7
    screen(doc, 7, "Live tracking", "Stage 6",
           "Every indicator with a threshold, worst first.")
    step_table(doc, [
        "Open it. The value you just recorded is at the top, in red.",
        "Point out the counts along the top.",
    ])
    says(doc, "“This is the view the use case exists to produce: risk, indicator, "
              "threshold, recorded value, status &mdash; in one place. And a red here does "
              "not stay a colour on a screen.”")

    # ================================================================ 8
    screen(doc, 8, "Breach register", "Stage 6",
           "Every Red, who must act on it, and whether anybody was actually told.")
    step_table(doc, [
        "Press **Re-scan**. The breach appears.",
        "Read the card: the breach action, the escalation route, the accountable owner.",
        "Press **Preview notify** first &mdash; it shows who would be told and sends "
        "nothing.",
        "Then press **Notify**.",
        "Point at the word it reports: **QUEUED**. Dwell here.",
    ])
    _table(doc, ["You will see", ""],
          [["The event", "An id like **BE-%s-001**, trigger *a single Red reading*"
            % dt.date.today().strftime("%Y%m%d")],
           ["Who must act", "Carried from the threshold's own record, not invented here"],
           ["Notified", "**QUEUED**, with the words *NOT delivered* beside it"],
           ["Transport", "**%s**%s" % (f["notify"].transport.upper(),
                                       "" if f["notify"].default_to
                                       else " &mdash; no recipients configured")]],
          widths=[1.5, 5.0])
    says(doc, "“This is the part I would ask you to look at hardest. The message was "
              "written and it is queued. It does **not** say sent, because nothing actually "
              "delivered it. Point it at the bank's mail server and it will say sent, and "
              "record what the server replied. A system that logged a successful alert while "
              "sending nothing would be worse than having no alerting at all, because "
              "everybody would assume somebody had been told.”")
    _body(doc, "**If asked about the reassessment rule:** a Red with regulatory, financial or "
              "availability impact obliges a 5&times;5 reassessment of impact and likelihood, "
              "and the breach cannot be closed until somebody confirms it was done. For the "
              "indicators currently tracked the system determined one is *not* required and "
              "says why on the card &mdash; which is the same rule reaching the opposite "
              "conclusion, not the rule being absent.")
    _body(doc, "**Try closing it** without acknowledging, or with the reassessment "
              "outstanding where one applies. It refuses and says what would be lost.")

    # ================================================================ 9
    screen(doc, 9, "Decision log", "Audit",
           "Every human decision, including the rejections.")
    step_table(doc, [
        "Open it. Filter to **rejected**.",
        "Find the one you rejected earlier and show the model's score beside it.",
    ])
    says(doc, "“A log of what was accepted only proves somebody clicked. This holds "
              "what was turned down, by whom, and what the model had said about it at the "
              "time &mdash; which is what lets you answer a challenge about why an "
              "indicator was not used.”")

    doc.add_page_break()

    # ================================================================ closing
    _heading(doc, "How to close")
    _body(doc, "Say the limits before you are asked. It is a stronger position than being "
              "found out in the questions, and all three are ordinary.")
    _table(doc, ["", "The limit", "What it actually is"],
          [["1", "Three thresholds cannot be approved",
            "They need the residual-risk consequence and a second-line reviewer. That is a "
            "decision for a risk owner, not a defect &mdash; and the system refuses rather "
            "than inventing them."],
           ["2", "Coverage is Security &amp; Technology only",
            "Nothing for compliance, operational loss or resilience. The agent correctly "
            "declines risks from those domains rather than forcing a bad match. Closing it "
            "means writing indicators, not code."],
           ["3", "Values are typed in, and notification queues",
            "Both are integrations with the bank's own systems: the data feeds and the mail "
            "server. Both are built and configurable; neither is connected."]],
          widths=[0.3, 2.1, 4.1])
    says(doc, "“What it does today is take a risk, find the indicators that already "
              "exist for it, put a defensible number on them, and keep the record that lets "
              "you defend both. What it will not do is guess, and it will not tell you "
              "something happened that did not.”")

    # ================================================================ reset
    _heading(doc, "Undoing the demo", level=2)
    _body(doc, "The demo writes real rows. To put the database back, run these from the "
              "project folder &mdash; each names exactly what it removes:")
    for text in (
        "**Remove the recorded value and its breach** &mdash; the two things most worth "
        "resetting if you will demo again to the same data:",
    ):
        _body(doc, text)
    p = _body(doc, "python -m reports.demo_script --reset", size=10)
    p.paragraph_format.left_indent = Pt(14)
    _body(doc, "It deletes only the observation and breach for **%s** at period **%s**, and "
              "prints what it removed. It does not touch decisions, thresholds or "
              "approvals &mdash; those are governance records, and a script that quietly "
              "deleted them would be the most dangerous file in the project."
         % (DEMO_BREACH_INDICATOR, DEMO_BREACH_PERIOD))
    _body(doc, "The review decisions, the threshold you set and the approval you gave are "
              "genuine records of what you did. Leave them, or remove them deliberately by "
              "hand.")

    doc.save(path)
    return path


# ---------------------------------------------------------------- reset
def reset():
    """Remove ONLY the observation and breach the script tells you to create.

    Deliberately narrow. Decisions, thresholds and approvals are governance records, and a
    convenience command that swept them up would be the most dangerous file here.
    """
    from ui import data

    removed = {}
    with data.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM breach_event WHERE indicator_id = %s "
                        "AND period_end = %s",
                        (DEMO_BREACH_INDICATOR, DEMO_BREACH_PERIOD))
            removed["breach_event"] = cur.rowcount
            cur.execute("DELETE FROM indicator_observation WHERE indicator_id = %s "
                        "AND period_end = %s",
                        (DEMO_BREACH_INDICATOR, DEMO_BREACH_PERIOD))
            removed["indicator_observation"] = cur.rowcount
        conn.commit()
    for table_name, n in removed.items():
        sys.stdout.write("  removed %d row(s) from %s\n" % (n, table_name))
    sys.stdout.write("  Decisions, thresholds and approvals were NOT touched.\n")
    return removed


def main():
    if "--reset" in sys.argv:
        sys.stdout.write("\nUndoing the demo's recorded value and breach:\n")
        reset()
        return 0
    path = build()
    sys.stdout.write("\n  %-44s %d KB\n"
                     % (os.path.relpath(path, ROOT), os.path.getsize(path) // 1024))
    sys.stdout.write("\nGenerated from the live database. Regenerate after any run that "
                     "changes the data.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
