"""No key the application writes may collide with a Streamlit widget key.

THE BUG THIS CATCHES, which shipped and was found by hand. `st.form("search")` registers
"search" as a widget key, and the search screen then did `st.session_state["search"] = result`
to hold the shortlist. Streamlit refuses to let a widget-backed key be assigned after the
widget exists, so pressing Search raised StreamlitAPIException and the first screen of the
demo died. Every page still RENDERED, which is why the render suite missed it - the collision
only fires on the write, and the write only happens when somebody presses the button.

So the rule is now structural rather than remembered: every key the app assigns is prefixed
`uc_`, and no widget key may use that prefix. Keys the app only READS (`reviewer`, `nav`) are
widget-backed by design and are untouched - reading a widget's value out of session_state is
the supported way to get it.

Pure source analysis: no database, no model, no Streamlit runtime. It belongs in the offline
suite precisely because the thing it protects is cheap to get wrong and expensive to find.
"""
from __future__ import annotations

import glob
import io
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PREFIX = "uc_"

# st.form("x"), st.text_input(..., key="x"), and friends all register "x" as a widget key.
WIDGET_KEY = re.compile(r'(?:st\.form\(\s*|key\s*=\s*)"([A-Za-z_][A-Za-z0-9_]*)"')
# only ASSIGNMENTS matter - reading a widget-backed key is legitimate
ASSIGNED = re.compile(r'session_state\[\s*"([A-Za-z_][A-Za-z0-9_]*)"\s*\]\s*=(?!=)')
# .pop() and .get() are reads, but a pop of a widget key is also refused by Streamlit
POPPED = re.compile(r'session_state\.pop\(\s*"([A-Za-z_][A-Za-z0-9_]*)"')


def app_sources():
    files = sorted(glob.glob(os.path.join(ROOT, "ui", "*.py")))
    app = os.path.join(ROOT, "app.py")
    if os.path.exists(app):
        files.append(app)
    return files


def scan():
    widget, written = {}, {}
    for path in app_sources():
        text = io.open(path, encoding="utf-8").read()
        name = os.path.relpath(path, ROOT)
        for key in WIDGET_KEY.findall(text):
            widget.setdefault(key, set()).add(name)
        for pattern in (ASSIGNED, POPPED):
            for key in pattern.findall(text):
                written.setdefault(key, set()).add(name)
    return widget, written


@unittest.skipUnless(os.path.isdir(os.path.join(ROOT, "ui")),
                     "the demonstration application is not part of this checkout")
class SessionKeysCannotCollide(unittest.TestCase):

    def setUp(self):
        self.widget, self.written = scan()

    def test_no_written_key_is_also_a_widget_key(self):
        """The exact failure that shipped: writing to a key a widget already owns."""
        clash = sorted(set(self.widget) & set(self.written))
        self.assertEqual(
            [], clash,
            "these keys are both a widget key and written to by the app, which Streamlit "
            "refuses at runtime: "
            + "; ".join("%s (widget in %s, written in %s)"
                        % (k, ", ".join(sorted(self.widget[k])),
                           ", ".join(sorted(self.written[k])))
                        for k in clash))

    def test_every_written_key_carries_the_prefix(self):
        """The prefix is what makes the rule hold for keys nobody has added yet."""
        bare = sorted(k for k in self.written if not k.startswith(PREFIX))
        self.assertEqual(
            [], bare,
            "every session_state key the app writes must start with %r so a future widget "
            "key cannot collide with it. Offending: %s"
            % (PREFIX, "; ".join("%s (in %s)" % (k, ", ".join(sorted(self.written[k])))
                                 for k in bare)))

    def test_no_widget_key_claims_the_app_prefix(self):
        """The other half of the same rule - the namespace has to stay reserved."""
        taken = sorted(k for k in self.widget if k.startswith(PREFIX))
        self.assertEqual(
            [], taken,
            "%r is reserved for keys the app writes; these widgets must be renamed: %s"
            % (PREFIX, ", ".join(taken)))

    def test_the_scan_actually_found_something(self):
        """A regex that silently matches nothing would make every test above pass."""
        self.assertTrue(self.widget, "no widget keys found - the scan is broken")
        self.assertTrue(self.written, "no written keys found - the scan is broken")
        self.assertIn("reviewer", self.widget,
                      "expected the sidebar name field among the widget keys")


if __name__ == "__main__":
    unittest.main(verbosity=2)
