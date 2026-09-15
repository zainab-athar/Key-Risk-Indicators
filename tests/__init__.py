"""Automated tests for the deterministic core of the agent.

WHAT IS TESTED HERE, AND WHY ONLY THIS.

Everything in this package is a PURE FUNCTION test: no database, no model calls, no
network, no files written. That is a deliberate boundary, not a shortcut. The functions
covered here are the ones that decide whether a threshold is right - band ordering,
zero-tolerance dilution, the statistical arithmetic, which band a recorded value falls
into, whether the model was allowed to smuggle a number through. If any of them regress,
the system produces a confidently wrong governance figure, and nothing downstream would
notice. That is exactly the class of defect a test suite has to catch.

The model-facing and database-facing paths are covered by `python main.py doctor` and by
the CLI walkthroughs in the runbook instead, because their correctness depends on live
state that a unit test would have to fake - and a faked answer proves nothing about the
real provider or the real schema.

Written against `unittest` from the standard library rather than pytest, so the suite runs
on a fresh clone with nothing installed beyond requirements.txt:

    python main.py test               # the whole suite, summarised
    python -m unittest discover -s tests -v
    python -m unittest tests.test_calculator -v
"""
