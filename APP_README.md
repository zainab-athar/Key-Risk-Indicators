# UC-33 — the demonstration application

A dark-themed Streamlit front end over the same code the command line runs.

> **AI recommends. Rules calculate. Data proves. Humans approve.**

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Then open <http://localhost:8501>. Requires the same `.env` and the same MySQL database as
the CLI — it reads and writes the identical tables.

---

## What it is, and what it is not

**It is a front end, not a second implementation.** Every guard, route, gate and refusal
comes from the stage modules. Search, review and thresholds go through `api/services`, which
is the layer the REST API already uses; sign-off and the breach register call
`stage5_signoff` and `stage6_tracking` directly. Nothing in `ui/` decides anything.

That is the point. A demo that re-implemented the quality bar or the approval gates would
drift from the real system exactly where it mattered — and the drift would only show up in
front of an audience. A fix in a stage module reaches this app without anyone remembering to
mirror it.

**There is no sample data and no fallback.** Every figure is read from MySQL at the moment
the page is drawn. If the database is unreachable the app says so and stops, because a screen
that quietly shows invented numbers is worse than one that refuses.

---

## The menu follows the pipeline

| Screen | Stage | What happens |
|---|---|---|
| **Overview** | 0 | What the library holds and what each stage has produced. Counted live |
| **Find indicators** | 2 | Describe a risk; get a ranked shortlist. **Records nothing** |
| **Review and decide** | 3 | Accept / reject / defer each candidate. **This is the governance event** |
| **Set a threshold** | 4 | See every derivable option with its arithmetic; record the one you pick |
| **Sign-off** | 5 | Five gates. Clearing them makes the proposal the rule |
| **Record a value** | 6 | Enter a measurement; it is evaluated immediately |
| **Live tracking** | 6 | Every tracked indicator, worst first |
| **Breach register** | 6 | Every Red, who must act, and whether anyone was told |
| **Decision log** | — | The audit trail, **including the rejections** |

Nothing is skippable out of order by accident: the threshold screen offers only indicators a
reviewer accepted, sign-off offers only thresholds somebody chose, and the breach register
contains only what recorded values actually produced.

---

## Design decisions worth knowing before you demo it

**No emoji and no icons, anywhere.** A green tick beside a threshold reads as approval; a
warning triangle beside a data gap reads as an error. In this system the first is a recorded
human decision and the second is a question waiting for a risk owner — two different things
that an icon would flatten into one. Status is a word — `APPROVED`, `QUEUED`, `RED`,
`CANNOT APPROVE` — because the word is what the database stores and what a committee paper
would print.

**Your name is asked for once, in the sidebar, and every write refuses without it.** A
decision log whose entries are attributed to nobody proves nothing about who approved
anything.

**The shortlist is held between the search and the review screens.** A recorded decision must
carry the score and wording the model actually produced for the candidate that was shown.
Re-running the search at the moment of recording could return different numbers — models are
not deterministic — and the audit trail would then describe a shortlist nobody ever saw.

**Connections are opened per action and closed, never cached.** Streamlit reruns the whole
script on every interaction. A pooled pymysql connection would be shared across browser
sessions and Streamlit's threads, which pymysql does not support, and would sit idle long
enough for MySQL's `wait_timeout` to close the socket underneath it.

**Errors are sentences, not tracebacks.** Each page catches its own failures and renders what
went wrong in a line, with the stack behind an expander for whoever has to fix it. A model
provider being unreachable says so and names the one thing to set — and says which screens
still work without it, which is all of them except ranking.

---

## A five-minute demo path

1. **Overview** — the library, the counts, and the four guardrails.
2. **Find indicators** — paste a real risk. Point out the held-back candidates and the
   reason each was held: the model returned them and the bar in code rejected them.
3. **Review and decide** — accept one, reject one. Try accepting a held-back one with no
   reason; the system refuses and says why.
4. **Set a threshold** — expand an option and show the trace. The arithmetic is there to be
   re-derived by hand.
5. **Sign-off** — open one that cannot be approved. The gate that refuses names itself, and
   the two fields it wants are the two nobody has supplied.
6. **Record a value** that breaches, then **Breach register** — scan, then Notify. It reports
   `QUEUED`, not sent, and says so in words.

That last step is the one to dwell on. The system will not claim a delivery it did not make.

---

## Testing

```bash
python -m unittest tests.app_render -v         # every screen renders AND its buttons work
python main.py test                            # 375 offline assertions, no DB or model
```

`tests/app_render.py` renders each screen headlessly, because a Streamlit page fails at
*render* time rather than import time — a wrong key or a `None` where a number was expected
parses cleanly and throws the first time somebody opens the tab. It skips cleanly when MySQL
is unreachable, so the offline suite still runs anywhere.

---

## Theme

`.streamlit/config.toml` plus `ui/theme.py`. The palette is the dark counterpart of the
blue-and-white used by the PDF and Word deliverables, so the demo and the documents read as
one product. Band colours keep their green/amber/red meaning at the contrast a projector
needs.
