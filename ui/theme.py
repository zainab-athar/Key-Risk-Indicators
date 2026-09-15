"""The look of the demo application, and the small set of components every page uses.

ONE PLACE FOR THE STYLING so the pages contain workflow and not decoration. Each page then
reads as the steps a reviewer takes, which is what somebody watching the demo is being asked
to follow.

NO EMOJI AND NO ICONS ANYWHERE. A green tick beside a threshold reads as approval, and a
warning triangle beside a data gap reads as an error, when in this system the first is a
recorded human decision and the second is a question waiting for an owner. Status is carried
by a word - APPROVED, QUEUED, RED - because the word is what the register actually stores and
what a committee paper would print.

The band colours are the dark-ground counterparts of the ones in the PDF and Word
deliverables, so the demo and the documents read as the same product.
"""
from __future__ import annotations

import streamlit as st

# ---------------------------------------------------------------- palette
INK = "#e6edf3"
MUTED = "#8b949e"
FAINT = "#6e7681"
GROUND = "#0d1117"
PANEL = "#161b22"
PANEL_2 = "#1c2430"
LINE = "#30363d"
BLUE = "#4c8dd9"
BLUE_DEEP = "#1f3864"

GREEN = "#3fb950"
AMBER = "#d29922"
RED = "#f85149"
GREY = "#6e7681"

BAND = {"green": GREEN, "amber": AMBER, "red": RED}

CSS = """
<style>
/* ---- shell ------------------------------------------------------------ */
#MainMenu, footer, header [data-testid="stStatusWidget"] { visibility: hidden; }
.block-container { padding-top: 2.2rem; padding-bottom: 4rem; max-width: 1180px; }

html, body, [class*="css"] { font-size: 15px; }

/* ---- sidebar ---------------------------------------------------------- */
section[data-testid="stSidebar"] { background: #0a0e14; border-right: 1px solid #30363d; }
section[data-testid="stSidebar"] .block-container { padding-top: 1.6rem; }

/* ---- headings --------------------------------------------------------- */
h1 { font-size: 1.65rem !important; font-weight: 650 !important; letter-spacing: -0.01em;
     color: #e6edf3 !important; margin-bottom: 0.15rem !important; }
h2 { font-size: 1.15rem !important; font-weight: 620 !important; color: #cdd9e5 !important;
     margin-top: 1.9rem !important; margin-bottom: 0.5rem !important;
     padding-bottom: 0.35rem; border-bottom: 1px solid #21262d; }
h3 { font-size: 1.0rem !important; font-weight: 600 !important; color: #adbac7 !important;
     margin-top: 1.25rem !important; }

/* ---- the one-line rule under a page title ----------------------------- */
.uc-sub { color: #8b949e; font-size: 0.93rem; margin: 0 0 1.4rem 0; line-height: 1.55; }

/* ---- status pill ------------------------------------------------------ */
.uc-pill { display: inline-block; padding: 1px 9px; border-radius: 3px; font-size: 0.72rem;
           font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase;
           border: 1px solid; white-space: nowrap; }

/* ---- alerts: a coloured left edge, never an icon ---------------------- */
.uc-alert { border-left: 3px solid; border-radius: 3px; padding: 0.7rem 0.95rem;
            margin: 0.55rem 0 0.9rem 0; font-size: 0.9rem; line-height: 1.6;
            background: #161b22; color: #cdd9e5; }
.uc-alert b, .uc-alert strong { color: #e6edf3; }
.uc-alert .uc-alert-title { display: block; font-weight: 700; letter-spacing: 0.04em;
            text-transform: uppercase; font-size: 0.72rem; margin-bottom: 0.3rem; }

/* ---- panel ------------------------------------------------------------ */
.uc-panel { background: #161b22; border: 1px solid #21262d; border-radius: 4px;
            padding: 0.9rem 1.1rem; margin-bottom: 0.9rem; }

/* ---- metric row ------------------------------------------------------- */
.uc-metrics { display: flex; gap: 0.7rem; flex-wrap: wrap; margin-bottom: 0.4rem; }
.uc-metric { flex: 1 1 130px; background: #161b22; border: 1px solid #21262d;
             border-top: 2px solid #4c8dd9; border-radius: 3px; padding: 0.7rem 0.85rem; }
.uc-metric .v { font-size: 1.5rem; font-weight: 650; color: #e6edf3; line-height: 1.15; }
.uc-metric .k { font-size: 0.72rem; color: #8b949e; text-transform: uppercase;
                letter-spacing: 0.07em; margin-top: 0.2rem; }

/* ---- key/value list --------------------------------------------------- */
.uc-kv { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
.uc-kv td { padding: 0.36rem 0.7rem 0.36rem 0; vertical-align: top;
            border-bottom: 1px solid #21262d; color: #cdd9e5; line-height: 1.55; }
.uc-kv td.k { color: #8b949e; width: 210px; white-space: nowrap; }
.uc-kv tr:last-child td { border-bottom: none; }

/* ---- monospace evidence block ----------------------------------------- */
.uc-trace { background: #0a0e14; border: 1px solid #21262d; border-radius: 3px;
            padding: 0.8rem 0.95rem; font-family: ui-monospace, "Cascadia Mono",
            Consolas, monospace; font-size: 0.79rem; line-height: 1.62; color: #adbac7;
            white-space: pre-wrap; overflow-x: auto; }

/* ---- tables ----------------------------------------------------------- */
[data-testid="stDataFrame"] { border: 1px solid #21262d; border-radius: 4px; }

/* ---- buttons ---------------------------------------------------------- */
.stButton > button { border-radius: 3px; font-weight: 550; font-size: 0.88rem;
                     border: 1px solid #30363d; }
.stButton > button[kind="primary"] { background: #2f6fb8; border-color: #3b7fc4; }
.stButton > button[kind="primary"]:hover { background: #3b7fc4; }

/* ---- inputs ----------------------------------------------------------- */
.stTextInput input, .stTextArea textarea, .stNumberInput input,
[data-baseweb="select"] > div { background: #0a0e14 !important; border-color: #30363d !important;
                                border-radius: 3px !important; }

/* ---- expander --------------------------------------------------------- */
[data-testid="stExpander"] { border: 1px solid #21262d; border-radius: 4px;
                             background: #12171e; }
[data-testid="stExpander"] summary { font-size: 0.88rem; font-weight: 550; }

/* ---- radio nav in the sidebar ----------------------------------------- */
section[data-testid="stSidebar"] [role="radiogroup"] label { padding: 0.24rem 0; }

/* ---- caption ---------------------------------------------------------- */
.uc-note { color: #8b949e; font-size: 0.82rem; line-height: 1.6; margin: 0.4rem 0 0.9rem 0; }
.uc-rule { border: none; border-top: 1px solid #21262d; margin: 1.5rem 0 1.1rem 0; }
</style>
"""

# tone -> (border/accent colour, label colour)
_TONE = {
    "info": BLUE,
    "good": GREEN,
    "warn": AMBER,
    "stop": RED,
    "plain": LINE,
}


def apply():
    """Inject the stylesheet. Called once per rerun from app.py."""
    st.markdown(CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------- components
def page_title(title, subtitle=None):
    st.markdown(f"# {title}")
    if subtitle:
        st.markdown(f"<p class='uc-sub'>{subtitle}</p>", unsafe_allow_html=True)


def pill(text, tone="plain"):
    """A status word. Returns HTML so it can be embedded in a line of prose."""
    colour = _TONE.get(tone, LINE)
    return (f"<span class='uc-pill' style='color:{colour};border-color:{colour};"
            f"background:{colour}1a'>{text}</span>")


def band_pill(band):
    """GREEN / AMBER / RED, coloured as the register colours them."""
    band = str(band or "").lower()
    colour = BAND.get(band, GREY)
    label = band.upper() if band in BAND else "NOT EVALUATED"
    return (f"<span class='uc-pill' style='color:{colour};border-color:{colour};"
            f"background:{colour}1a'>{label}</span>")


def alert(body, tone="info", title=None):
    """A message with a coloured left edge and no icon.

    `title` is a short word in caps - CANNOT APPROVE, QUEUED, RECORDED - because the demo is
    about what the system decided, and the decision is the thing to read first.
    """
    colour = _TONE.get(tone, LINE)
    head = (f"<span class='uc-alert-title' style='color:{colour}'>{title}</span>"
            if title else "")
    st.markdown(
        f"<div class='uc-alert' style='border-left-color:{colour}'>{head}{body}</div>",
        unsafe_allow_html=True)


def note(text):
    st.markdown(f"<p class='uc-note'>{text}</p>", unsafe_allow_html=True)


def rule():
    st.markdown("<hr class='uc-rule'>", unsafe_allow_html=True)


def metrics(pairs):
    """A row of figures. pairs: [(value, label), ...]"""
    cells = "".join(
        f"<div class='uc-metric'><div class='v'>{v}</div><div class='k'>{k}</div></div>"
        for v, k in pairs)
    st.markdown(f"<div class='uc-metrics'>{cells}</div>", unsafe_allow_html=True)


def kv(pairs):
    """A definition list. pairs: [(key, value_html), ...]. None values render as a dash."""
    rows = "".join(
        f"<tr><td class='k'>{k}</td><td>{'&mdash;' if v in (None, '') else v}</td></tr>"
        for k, v in pairs)
    st.markdown(f"<table class='uc-kv'>{rows}</table>", unsafe_allow_html=True)


def trace(text):
    """The arithmetic, verbatim and monospaced, so it can be re-derived by eye."""
    import html
    st.markdown(f"<div class='uc-trace'>{html.escape(str(text or ''))}</div>",
                unsafe_allow_html=True)


def panel(html_body):
    st.markdown(f"<div class='uc-panel'>{html_body}</div>", unsafe_allow_html=True)


def escape(text):
    import html
    return html.escape(str(text if text is not None else ""))
