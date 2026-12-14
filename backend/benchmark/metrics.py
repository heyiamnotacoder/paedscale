"""Benchmark endpoints and drug-clustered bootstrap (harness only).

Rows are dicts with at least {"drug": str, "fe": float} (fe = fold error, predicted / reference).
Aggregation is drug-weighted by default (each drug counts once; Amendment 1 §5).
"""

from __future__ import annotations

import itertools
import math
import random
from statistics import NormalDist
from typing import Callable, Optional

from engine.concordance import CONCORDANCE_BAND  # CLAUDE.md / PROTOCOL.md; Amendment 2 §8

TWOFOLD_BAND = (0.5, 2.0)
SEED = 20261127  # bootstrap seed, pre-registered (PROTOCOL.md); both evaluations use it
_EPS = 1e-12


def _within(fe: float, band: tuple[float, float]) -> float:
    return float(band[0] - _EPS <= fe <= band[1] + _EPS)


def by_drug(rows: list[dict]) -> dict[str, list[dict]]:
    g: dict[str, list[dict]] = {}
    for r in rows:
        g.setdefault(r["drug"], []).append(r)
    return g


def _mean(xs):
    return sum(xs) / len(xs)


def weighted(rows: list[dict], f: Callable[[dict], float], weight: str) -> float:
    if weight == "pair":
        return _mean([f(r) for r in rows])
    return _mean([_mean([f(r) for r in rs]) for rs in by_drug(rows).values()])


def summarize(rows: list[dict], weight: str = "drug") -> dict:
    """AAFE, AFE and band shares for a set of pairs."""
    if not rows:
        return {"n_pairs": 0, "n_drugs": 0}
    lg = lambda r: math.log10(r["fe"])
    out = {
        "n_pairs": len(rows),
        "n_drugs": len(by_drug(rows)),
        "aafe": 10 ** weighted(rows, lambda r: abs(lg(r)), weight),
        "afe": 10 ** weighted(rows, lg, weight),
        "within_1_5": weighted(rows, lambda r: _within(r["fe"], CONCORDANCE_BAND), weight),  # 0.67–1.5
        "within_2": weighted(rows, lambda r: _within(r["fe"], TWOFOLD_BAND), weight),
    }
    if all("in_range" in r for r in rows):
        out["within_label_range"] = weighted(rows, lambda r: float(r["in_range"]), weight)
    return out


def cluster_bootstrap_ci(rows: list[dict], stat: Callable[[list[dict]], float], *,
                         n_boot: int = 10000, seed: int = 20261127, level: float = 0.95) -> dict:
    """BCa CI for `stat`, resampling drugs (clusters) with replacement.

    Falls back to the percentile interval when BCa is undefined (e.g. degenerate
    bootstrap distribution or a jackknife with zero spread).
    """
    groups = list(by_drug(rows).values())
    k = len(groups)
    theta = stat(rows)
    rng = random.Random(seed)
    boots = []
    for _ in range(n_boot):
        # relabel each draw so a drug drawn twice counts as two clusters downstream
        sample = [{**r, "drug": f"{r['drug']}#{j}"} for j in range(k) for r in groups[rng.randrange(k)]]
        boots.append(stat(sample))
    boots.sort()
    alpha = (1 - level) / 2
    nd = NormalDist()

    def pct(p):
        i = min(n_boot - 1, max(0, int(round(p * (n_boot - 1)))))
        return boots[i]

    method = "bca"
    try:
        # ties count half, so a lumpy bootstrap distribution does not bias z0
        below = (sum(b < theta for b in boots) + 0.5 * sum(b == theta for b in boots)) / n_boot
        if below in (0.0, 1.0) or k < 3:
            raise ValueError("degenerate or too few clusters for a jackknife")
        z0 = nd.inv_cdf(below)
        jack = [stat([r for j, g in enumerate(groups) if j != i for r in g]) for i in range(k)]
        jm = _mean(jack)
        num = sum((jm - j) ** 3 for j in jack)
        den = 6.0 * (sum((jm - j) ** 2 for j in jack) ** 1.5)
        if den == 0:
            raise ValueError("no jackknife spread")
        a = num / den
        def adj(q):
            z = nd.inv_cdf(q)
            denom = 1 - a * (z0 + z)
            if denom <= 0:
                raise ValueError("BCa adjustment undefined")
            return nd.cdf(z0 + (z0 + z) / denom)
        lo, hi = pct(adj(alpha)), pct(adj(1 - alpha))
    except (ValueError, ArithmeticError):
        method = "percentile"
        lo, hi = pct(alpha), pct(1 - alpha)
    return {"estimate": theta, "lo": lo, "hi": hi, "level": level, "method": method,
            "n_boot": n_boot, "n_clusters": k, "seed": seed}


def sign_flip_p(diffs: list[float]) -> Optional[float]:
    """Exact two-sided sign-flip permutation p on drug-level differences (clearance
    Amendment 1 §8). A tied (zero) difference does not change the p-value."""
    if not diffs:
        return None
    obs = abs(sum(diffs))
    hits = sum(abs(sum(s * d for s, d in zip(signs, diffs))) >= obs - 1e-12
               for signs in itertools.product((1, -1), repeat=len(diffs)))
    return hits / 2 ** len(diffs)


def t_interval(xs: list[float], level: float = 0.95) -> tuple[float, float, float]:
    """Mean and Student-t interval of drug-level differences (post hoc sensitivity, label
    Amendment 4 / clearance Amendment 27)."""
    from scipy import stats
    n = len(xs)
    m = sum(xs) / n
    se = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1) / n)
    half = stats.t.ppf(0.5 + level / 2, n - 1) * se
    return float(m), float(m - half), float(m + half)


def holm_adjust(ps: dict[str, Optional[float]]) -> dict[str, Optional[float]]:
    """Holm step-down adjusted p-values; None stays None."""
    items = sorted(((p, k) for k, p in ps.items() if p is not None))
    m, adj, running = len(items), {}, 0.0
    for i, (p, k) in enumerate(items):
        running = max(running, min(1.0, (m - i) * p))
        adj[k] = running
    return {k: adj.get(k) for k in ps}
