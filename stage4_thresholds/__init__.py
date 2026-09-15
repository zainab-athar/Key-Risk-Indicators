"""Stage 4 - Build the Threshold Engine.

Turns an indicator a human accepted in Stage 3 into a PROPOSED green/amber/red
threshold. Nothing here is activated; activation with an effective date and a version
number is Stage 5.

The governing principle, and the reason this stage is split across several small files
rather than one: **AI recommends, rules calculate.** Those two things must be separable
by reading the code, not just asserted in a document.

  methods.py     the CLOSED catalogue of calculation methods. The AI must return one of
                 these codes; anything else is rejected. Task 4.4 is only enforceable
                 because this list is fixed in code.
  binding.py     tasks 4.1 + 4.2 - is the number already mandated, or is this
                 zero-tolerance? Both run BEFORE the AI is consulted. No AI calls.
  recommend.py   task 4.4 - the ONLY file here that talks to a model. It asks for a
                 method code and a direction, never a number.
  calculator.py  task 4.3 - the arithmetic, in plain Python, with a trace of every step
                 so a human can re-derive the figures by hand. No AI calls.
  validate.py    task 4.5 - overlapping/reversed bands, thin data, and above all
                 zero-tolerance dilution. A FAIL is recorded as blocked, not proposed.
  engine.py      runs the four checks in the mandated order.
  store.py       the writes. Only ever to Stage 4's own tables.
  cli.py         the surface, reached via `python main.py thresholds`.

Order matters: asking the AI first and checking mandates afterwards would mean a model
had already suggested an approach for a figure the bank has no authority to change, and
whoever read that suggestion would be anchored by it.
"""
