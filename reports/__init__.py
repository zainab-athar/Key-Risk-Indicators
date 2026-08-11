"""Excel deliverables for humans. Nothing in the system reads these back.

  demo_workbook.py      6 real risks through the live agent, 4 sheets. USES AI
                        (~8 calls, a few minutes) - build before a meeting, not during
  overview_workbook.py  the Stage 0-3 reference sheet, 9 sheets. Makes NO AI calls, and
                        every number is read live at build time, so it is free to re-run
                        and cannot silently go stale
"""
