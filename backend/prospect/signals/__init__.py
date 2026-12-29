"""Buying signals (engine 8, Phase 2; docs/phase2/PHASE2_PLAN.md, D-028).

Company events are observed facts: dated, from the company's own sources, seller-independent and reused
by every seller. A seller's relevance, why now and angle are inferred and assessed apart (PR 2.4–2.5).

  events.py    store an event with its evidence observations; dedupe by fingerprint; never delete
  hiring.py    hiring rules on stored job postings: role posted (never "hired"), hiring surge (only
               with comparable history from repeated reads of the same board), reposts
  lookback.py  the 90-day look-back: run the rules on what is stored, record the four signal states
  view.py      what the company panel shows: events with their date meaning, source and checks

No model calls, no network requests: the job boards are read by fit research (prospect/sources).
"""

WINDOW_DAYS = 90
