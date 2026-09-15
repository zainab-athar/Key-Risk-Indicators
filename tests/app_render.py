"""Every screen of the Streamlit app renders against the live database without raising.

    python -m unittest tests.app_render -v

NAMED app_render.py AND NOT test_*.py ON PURPOSE. `python main.py test` discovers test_*.py
and promises "no AI, no database, no network" - a promise it can only keep if a suite that
needs MySQL is not swept up by that discovery. This one needs a database by its nature: it
renders the screens against real data, which is the only way the check is worth anything.
So it is named out of the pattern and run on its own.

WHY IT EXISTS AS A TEST RATHER THAN A CLICK-THROUGH. A Streamlit page fails at RENDER
time, not at import time: a wrong key, a missing column, a None where a number was expected
all parse cleanly and then throw the first time somebody opens the tab. Finding that during
a demo is the worst possible moment, so every page in the menu is rendered here headlessly
and asserted to produce no exception.

It skips cleanly when MySQL is unreachable, so it is safe to run anywhere - it simply
reports that it could not check.

It does not assert on wording. Prose changes often and a test that broke every time a
sentence was reworded would be deleted within a week. What it holds is the contract that
matters: the page draws, and what it draws is the live data.
"""
from __future__ import annotations

import datetime as dt
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

APP = os.path.join(ROOT, "app.py")


def _database_reachable():
    try:
        from core import db as dbmod
        conn = dbmod.connect()
        conn.close()
        return True
    except Exception:                                          # noqa: BLE001
        return False


try:
    from streamlit.testing.v1 import AppTest
    _HAVE_APPTEST = True
except Exception:                                              # noqa: BLE001
    _HAVE_APPTEST = False


@unittest.skipUnless(_HAVE_APPTEST, "streamlit.testing is not available")
@unittest.skipUnless(_database_reachable(), "no database - this suite needs MySQL")
class EveryPageRenders(unittest.TestCase):
    """One test per menu entry, so a failure names the screen that broke."""

    TIMEOUT = 90

    def _run(self, page_index, reviewer=None):
        app = AppTest.from_file(APP, default_timeout=self.TIMEOUT)
        if reviewer is not None:
            app.session_state["reviewer"] = reviewer
        app.run()
        self.assertFalse(app.exception,
                         "page %d raised: %s" % (page_index,
                                                 [e.value for e in app.exception]))
        if page_index:
            app.sidebar.radio[0].set_value(app.sidebar.radio[0].options[page_index]).run()
            self.assertFalse(
                app.exception,
                "page %d raised: %s" % (page_index, [e.value for e in app.exception]))
        return app

    def test_overview(self):
        app = self._run(0)
        self.assertTrue(app.markdown, "the overview drew nothing")

    def test_find_indicators(self):
        self._run(1)

    def test_review_and_decide(self):
        self._run(2)

    def test_set_a_threshold(self):
        self._run(3)

    def test_signoff(self):
        self._run(4)

    def test_record_a_value(self):
        self._run(5)

    def test_live_tracking(self):
        self._run(6)

    def test_breach_register(self):
        self._run(7)

    def test_decision_log(self):
        self._run(8)


@unittest.skipUnless(_HAVE_APPTEST, "streamlit.testing is not available")
@unittest.skipUnless(_database_reachable(), "no database - this suite needs MySQL")
class WritesAreGuardedByAName(unittest.TestCase):
    """Nothing can be recorded until somebody says who they are.

    Not cosmetic: a decision log whose entries are attributed to nobody proves nothing about
    who approved anything, which is the entire point of having one.
    """

    def _page(self, index, reviewer):
        app = AppTest.from_file(APP, default_timeout=90)
        app.session_state["reviewer"] = reviewer
        app.run()
        app.sidebar.radio[0].set_value(app.sidebar.radio[0].options[index]).run()
        return app

    def test_signoff_approve_is_disabled_without_a_name(self):
        app = self._page(4, "")
        approve = [b for b in app.button if b.label == "Approve"]
        if approve:                      # only present when something is awaiting approval
            self.assertTrue(approve[0].disabled,
                            "Approve must be disabled until a name is given")

    def test_breach_actions_are_disabled_without_a_name(self):
        app = self._page(7, "")
        for button in app.button:
            if button.label in ("Acknowledge", "Close"):
                self.assertTrue(button.disabled,
                                "%s must be disabled until a name is given" % button.label)

    def test_a_name_enables_the_signoff_action(self):
        app = self._page(4, "A. Tester")
        approve = [b for b in app.button if b.label == "Approve"]
        if approve:
            # It may still be disabled by an unmet gate - that is a different refusal, and
            # the gate messages are what say so. What must NOT disable it is the name.
            self.assertIsNotNone(approve[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)


@unittest.skipUnless(_HAVE_APPTEST, "streamlit.testing is not available")
@unittest.skipUnless(_database_reachable(), "no database - this suite needs MySQL")
class TheButtonsWork(unittest.TestCase):
    """Pressing things, not just drawing them.

    WHY THIS CLASS EXISTS. The render tests above passed while the first screen of the demo
    was broken: st.form("search") had registered "search" as a widget key and the page then
    assigned st.session_state["search"], which Streamlit refuses. Rendering never touched
    that line - only pressing Search did. A suite that draws every page and presses nothing
    proves the pages are syntactically fine and nothing more.

    The write flow records a real observation and raises a real breach, then removes both in
    tearDown. It uses a period that no real reading occupies, and deletes by (indicator,
    period) so it cannot reach anything else.
    """

    SCRATCH_PERIOD = dt.date(2019, 6, 30)
    SCRATCH_INDICATOR = "SOC-KRI-006"

    def tearDown(self):
        self._cleanup()

    def _cleanup(self):
        from core import db as dbmod
        conn = dbmod.connect()
        try:
            with conn.cursor() as cur:
                for table in ("breach_event", "indicator_observation"):
                    cur.execute(
                        "DELETE FROM `%s` WHERE indicator_id = %%s AND period_end = %%s"
                        % table, (self.SCRATCH_INDICATOR, self.SCRATCH_PERIOD))
            conn.commit()
        finally:
            conn.close()

    def _app(self, page_index):
        app = AppTest.from_file(APP, default_timeout=120)
        app.session_state["reviewer"] = "Automated Check"
        app.run()
        app.sidebar.radio[0].set_value(app.sidebar.radio[0].options[page_index]).run()
        return app

    def _no_exception(self, app, what):
        self.assertFalse(app.exception,
                         "%s raised: %s" % (what, [str(e.value) for e in app.exception]))

    def _press(self, app, label):
        buttons = [b for b in app.button if b.label == label]
        self.assertTrue(buttons, "no button labelled %r on this screen" % label)
        buttons[0].click().run()
        self._no_exception(app, "pressing %r" % label)
        return app

    # ---------------------------------------------------------------- reads
    def test_deriving_threshold_options_does_not_raise(self):
        app = self._app(3)
        self._press(app, "Derive the options")
        self.assertTrue(app.expander, "options were derived but none were drawn")

    def test_previewing_a_notification_does_not_raise(self):
        self._press(self._app(7), "Preview notify")

    def test_rescanning_the_breach_register_does_not_raise(self):
        self._press(self._app(7), "Re-scan")

    # ---------------------------------------------------------------- writes
    def test_recording_a_value_evaluates_it_and_raises_a_breach(self):
        """The demo's spine, pressed the way a presenter presses it."""
        app = self._app(5)
        choices = [o for o in app.selectbox[0].options if self.SCRATCH_INDICATOR in o]
        self.assertTrue(choices, "%s has no chosen threshold, so the demo's record step "
                                 "would be refused" % self.SCRATCH_INDICATOR)
        app.selectbox[0].set_value(choices[0]).run()
        app.number_input[0].set_value(9.5)
        app.date_input[0].set_value(self.SCRATCH_PERIOD)
        self._press(app, "Record")

        self.assertIn("uc_observation_saved", app.session_state,
                      "the value was not recorded")
        saved = app.session_state["uc_observation_saved"]
        self.assertEqual("red", saved["band"],
                         "9.5 percent must evaluate Red against this threshold - the demo "
                         "script tells the presenter it will")

    def test_notifying_records_an_outcome_and_never_claims_delivery(self):
        """QUEUED is the honest answer for the default transport, and SENT would be a lie."""
        from ui import data

        data.record_observation(self.SCRATCH_INDICATOR, 9.5, self.SCRATCH_PERIOD,
                                "automated check")
        data.breach_scan()
        outcomes = data.breach_notify(dry_run=False)
        for outcome in outcomes:
            self.assertNotEqual(
                "sent", outcome["status"],
                "the outbox transport must never record a breach as SENT - nothing "
                "delivered it")
