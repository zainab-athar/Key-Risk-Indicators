"""Stage 3 - Add the Human Check: a reviewer rules on each candidate, on the record.

  review.py            the interactive session - shortlist, detail on request,
                       accept / reject / defer, then save
  store.py             THE ONLY MODULE THAT WRITES to the database, and only to the two
                       tables below - never to a Stage 0 table
  05_stage3_schema.sql review_session + review_decision. Additive and idempotent

Accepting an indicator means "yes, this should measure this risk" and nothing more.
No threshold is set and nothing is activated - that is Stage 4 onwards.
"""
