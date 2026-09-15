"""UC-33 - AI Agent for Indicator Identification & Threshold Recommendation.

    python -m streamlit run app.py

A demonstration front end over the same code the command line runs. Every figure on every
screen is read from MySQL at the moment it is drawn, every decision it records is written
through the same stage modules the CLI writes through, and nothing here re-implements a rule.

    AI recommends.  Rules calculate.  Data proves.  Humans approve.

THE MENU FOLLOWS THE PIPELINE, top to bottom, because that is the order a reviewer actually
works in and the order the demo should be walked in. Nothing is skippable out of sequence by
accident: the threshold page offers only indicators a reviewer accepted, sign-off offers only
thresholds somebody chose, and the breach register only contains what recorded values
actually produced.

NO EMOJI AND NO ICONS. Status is a word - RED, QUEUED, CANNOT APPROVE - because the word is
what the database stores and what a committee paper would print. See ui/theme.py.
"""
from __future__ import annotations

import traceback

import streamlit as st

st.set_page_config(page_title="UC-33 Indicator & Threshold Agent",
                   layout="wide",
                   initial_sidebar_state="expanded",
                   menu_items={"Get help": None, "Report a bug": None, "About": None})

from ui import data, theme                                     # noqa: E402
from ui import (page_breaches, page_log, page_overview, page_review,  # noqa: E402
                page_signoff, page_thresholds, page_tracking)

PAGES = [
    ("Overview", "Stage 0", page_overview.render),
    ("Find indicators", "Stage 2", page_review.render_search),
    ("Review and decide", "Stage 3", page_review.render_review),
    ("Set a threshold", "Stage 4", page_thresholds.render),
    ("Sign-off", "Stage 5", page_signoff.render),
    ("Record a value", "Stage 6", page_tracking.render_record),
    ("Live tracking", "Stage 6", page_tracking.render_table),
    ("Breach register", "Stage 6", page_breaches.render),
    ("Decision log", "Audit", page_log.render),
]

PRINCIPLE = "AI recommends. Rules calculate. Data proves. Humans approve."


def sidebar():
    """The menu, the signed-in name, and one honest line about the database."""
    with st.sidebar:
        st.markdown(
            "<div style='font-size:1.05rem;font-weight:650;color:#e6edf3;"
            "letter-spacing:-0.01em'>UC-33</div>"
            "<div style='font-size:0.78rem;color:#8b949e;line-height:1.45;"
            "margin:0.15rem 0 0.2rem 0'>Indicator Identification &amp;<br>"
            "Threshold Recommendation</div>"
            f"<div style='font-size:0.72rem;color:#4c8dd9;line-height:1.5;"
            f"margin-bottom:1.1rem'>{PRINCIPLE}</div>",
            unsafe_allow_html=True)

        labels = [f"{name}  ·  {stage}" for name, stage, _ in PAGES]
        picked = st.radio("Menu", labels, label_visibility="collapsed",
                          key="nav")
        index = labels.index(picked)

        st.markdown("<hr class='uc-rule'>", unsafe_allow_html=True)

        # WHO IS DOING THIS. Every decision the app records carries a name, so it is asked
        # for once here rather than on each form. A blank name is not silently accepted -
        # the pages that write refuse without it, the same way the CLI does.
        st.markdown("<div style='font-size:0.72rem;color:#8b949e;text-transform:uppercase;"
                    "letter-spacing:0.07em;margin-bottom:0.3rem'>Signed in as</div>",
                    unsafe_allow_html=True)
        st.text_input("Your name", key="reviewer", label_visibility="collapsed",
                      placeholder="your name")
        if not (st.session_state.get("reviewer") or "").strip():
            st.markdown("<div style='font-size:0.76rem;color:#d29922;line-height:1.5'>"
                        "Required before anything can be recorded.</div>",
                        unsafe_allow_html=True)

        st.markdown("<hr class='uc-rule'>", unsafe_allow_html=True)
        ok, detail = data.db_ready()
        colour = "#3fb950" if ok else "#f85149"
        word = "CONNECTED" if ok else "UNREACHABLE"
        st.markdown(
            f"<div style='font-size:0.72rem;color:#8b949e;text-transform:uppercase;"
            f"letter-spacing:0.07em'>Database</div>"
            f"<div style='font-size:0.78rem;color:{colour};font-weight:650;"
            f"margin-top:0.15rem'>{word}</div>"
            f"<div style='font-size:0.74rem;color:#6e7681;line-height:1.5;"
            f"margin-top:0.1rem'>{theme.escape(detail)}</div>",
            unsafe_allow_html=True)

        return index, ok


def main():
    theme.apply()
    index, db_ok = sidebar()
    name, stage, render = PAGES[index]

    if not db_ok:
        theme.page_title(name, stage)
        theme.alert(
            "The application could not reach MySQL, so nothing on this screen would be "
            "real. Every figure here is read from the database when the page is drawn - "
            "there is no sample data to fall back on, deliberately, because a demo that "
            "silently shows invented numbers is worse than one that stops.<br><br>"
            "Check that MySQL is running and that <b>.env</b> carries the right "
            "<b>KRI_DB_HOST</b>, <b>KRI_DB_USER</b> and <b>KRI_DB_PASS</b>, then reload.",
            tone="stop", title="Cannot continue")
        return

    try:
        render()
    except Exception as exc:                                   # noqa: BLE001
        # A traceback in front of an audience says nothing useful. The failure is named in
        # a sentence, and the detail is put behind an expander for whoever has to fix it.
        theme.alert(
            f"<b>{theme.escape(type(exc).__name__)}</b> &mdash; "
            f"{theme.escape(str(exc)[:400])}",
            tone="stop", title="This step could not complete")
        with st.expander("Technical detail"):
            theme.trace("".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__)))


# Streamlit executes this file top to bottom on every rerun, as __main__. main() is called
# directly and NOT wrapped in sys.exit(): SystemExit aborts the script run, which leaves the
# page half-drawn and shows up as a timeout rather than as an error anyone can read.
main()
