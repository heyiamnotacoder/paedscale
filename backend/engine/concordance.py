"""
PaedScale — the concordance band (CLAUDE.md "Rules that must not regress").

A PaedScale dose agrees with a reference (guideline, label or another regimen) when
their ratio lies within 0.67–1.5×. One definition, shared by the agent and the benchmark.
"""

from __future__ import annotations

CONCORDANCE_BAND = (0.67, 1.5)
CONCORDANCE_LABEL = "0.67–1.5×"


def within_concordance(ratio: float) -> bool:
    lo, hi = CONCORDANCE_BAND
    return lo <= ratio <= hi
