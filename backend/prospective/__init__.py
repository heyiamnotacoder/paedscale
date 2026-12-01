"""
PaedScale prospective validation at AIIMS (issue #19) — HARNESS ONLY.

A silent-mode observational study: the deterministic engine predicts each child's drug levels
from routine dosing records and the predictions are compared with the levels the lab measured.
The protocol, analysis plan and data dictionary are in docs/prospective/.

Like benchmark/, this package is never imported by product code (engine/, api/, agents/,
retrieval/); tests/test_prospective_guards.py enforces that. It holds no patient data: real
records go in prospective/data/ (gitignored) and only ever inside AIIMS. CI runs the whole
pipeline on a synthetic cohort.
"""
