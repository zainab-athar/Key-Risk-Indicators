"""Stage 2 - Build the Search Tool: a risk in, a vetted shortlist out.

The AI ranks the catalogue; three guards then run in CODE, after the model has replied,
because the model is trusted for judgement but not for restraint.

  search.py   THE CORE - resolve the risk, rank, drop invented ids, re-read facts from
              the database, then apply the quality bar and the overlap check
  dq.py       guard 1 - indicator type authority (the type column wins, never the id)
  dedupe.py   guard 3 - near-duplicate detection, two-stage
  cli.py      quick look at a shortlist; records nothing

Guard 2 - the quality bar - lives in search.py because it is a policy applied to the
model's reply rather than a separate tool. Its thresholds are in core.config.
"""
