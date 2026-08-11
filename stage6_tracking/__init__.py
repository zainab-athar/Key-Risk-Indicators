"""Stage 6 (started) - recording measured values and showing the tracking table.

This is the half of Stage 6 that unblocks everything else. Two capabilities:

  record.py  a human enters the observed value for an indicator for a period. This is
             the ONLY way indicator_observation gets populated - nothing in this project
             fabricates a measurement.
  track.py   the table: risk, indicator, chosen threshold, recorded values, and the
             green/amber/red status each value evaluates to.

Why this matters beyond itself: Stage 4's statistical route cannot compute a mean or a
standard deviation without history, so 15 of the 80 indicators are stuck until values
exist. Recording is what unsticks them - after enough periods, those indicators can be
re-based statistically instead of relying on a hand-entered starting threshold.

NOT built here (the rest of Stage 6): automatic ingestion from source systems, breach
notification, and escalation routing. Evaluation here is for display - it drives no alerts,
because nothing is signed off yet (Stage 5).
"""
