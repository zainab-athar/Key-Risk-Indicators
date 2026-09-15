"""Shared plumbing used by every stage.

Nothing here is specific to one stage, which is exactly why it is not inside a stage
folder. Imports only ever point INWARD to core - a stage never imports from another
stage, so adding Stage 4 cannot tangle Stage 2 and Stage 3 together.

  config    every setting and tuning knob, read from .env
  db        all database READS (provably read-only - every statement is a SELECT)
  llm       the only place that talks to an AI provider
  textsim   dependency-free wording similarity, used by duplicate detection
"""
