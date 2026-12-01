"""
Predictive-performance metrics for the AIIMS study (issue #19; definitions in
docs/prospective/sap.md).

Fold error = predicted / observed for one level. Over a set of levels:
- AFE (average fold error) = 10^mean(log10 FE): bias; 1 is unbiased.
- AAFE (absolute average fold error) = 10^mean(|log10 FE|): precision; 1 is perfect.
- Share within 0.67–1.5× (the PaedScale concordance band) and within 0.8–1.25×; edges count.

Confidence intervals resample PATIENTS with replacement (a cluster bootstrap), so the levels of
one child are never treated as independent. Seeded, so a rerun gives the same numbers.
"""

from __future__ import annotations

import math
from typing import Callable

import numpy as np

BANDS = {"within_0_67_1_5": (0.67, 1.5), "within_0_8_1_25": (0.8, 1.25)}
DEFAULT_SEED = 20261201
_EPS = 1e-12          # float slack at the band edges


def within(value: float, band: tuple[float, float]) -> bool:
    """True when value lies in the band; the edges count."""
    return band[0] - _EPS <= value <= band[1] + _EPS


def _share(values: list[float], lo: float, hi: float) -> float:
    return sum(within(v, (lo, hi)) for v in values) / len(values)


def fold_error_summary(fold_errors: list[float]) -> dict:
    """n, AFE, AAFE and the share within each band (None for an empty set)."""
    n = len(fold_errors)
    if n == 0:
        return {"n": 0, "afe": None, "aafe": None, **{k: None for k in BANDS}}
    logs = [math.log10(f) for f in fold_errors]
    return {
        "n": n,
        "afe": 10 ** (sum(logs) / n),
        "aafe": 10 ** (sum(abs(x) for x in logs) / n),
        **{k: _share(fold_errors, lo, hi) for k, (lo, hi) in BANDS.items()},
    }


def cluster_bootstrap(rows: list[dict], statistic: Callable[[list[dict]], dict], *,
                      n_boot: int, seed: int) -> dict:
    """Percentile 95% CIs of each value `statistic` returns, resampling rows' `cluster`.

    `statistic` maps a list of rows to {name: number or None}; each name gets its own CI from
    the same resamples (a None in a resample is skipped for that name).
    """
    clusters: dict = {}
    for r in rows:
        clusters.setdefault(r["cluster"], []).append(r)
    keys = list(clusters)
    rng = np.random.default_rng(seed)
    reps: list[dict] = []
    for _ in range(n_boot if keys else 0):
        drawn = rng.integers(0, len(keys), size=len(keys))
        reps.append(statistic([row for i in drawn for row in clusters[keys[i]]]))
    names = list(reps[0]) if reps else list(statistic([]))
    ci95 = {}
    for name in names:
        values = [r[name] for r in reps if r[name] is not None]
        ci95[name] = tuple(float(x) for x in np.percentile(values, [2.5, 97.5])) \
            if values else (None, None)
    return {"replicates": reps, "ci95": ci95}
