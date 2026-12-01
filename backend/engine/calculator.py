"""
PaedScale — web dosing calculator (issue #16). Deterministic: no LLM, no network, no key.

The clinician types adult PK they already trust, each value with its source, and gets the
engine dose with its 90% parameter-uncertainty band, plus an age sweep: dose per kg from a
24-week preterm newborn to 18 years at median weight-for-age, with the band and the naive
weight-linear line. The PK is user-supplied and unverified, so every result is UNGRADED
(`graded: False`, `pk_source: "user"`): no A–D grade and no guideline concordance. The math
is the engine's (compute_pediatric_dose and the seeded maturation-curve draws of
engine/uncertainty.py), the same functions the agent path calls.

Cite-or-abstain: a PK value whose source is missing or does not look like a PMID, a DOI or a
DailyMed set ID is refused. This is a format check only; the source is not looked up.
"""

from __future__ import annotations

import copy
import json
import math
import random
import re
from functools import lru_cache
from typing import Iterator, Optional

from engine.constants import MATURATION
from engine.growth import CITATIONS as GROWTH_CITATIONS, median_weight_kg
from engine.pk_engine import compute_pediatric_dose, result_to_dict
from engine.uncertainty import (DEFAULT_SEED, INTERACTIVE_DRAWS, SAFETY_BOUNDS, _quantiles,
                                dose_uncertainty_interval, sample_curve)

UNGRADED_LABEL = "Ungraded — user-supplied PK, not verified by PaedScale"

# PMID: 4–9 digits, no leading zero (PubMed IDs run past 40 million). DOI: the Crossref
# pattern 10.<4-9 digits>/<suffix>. DailyMed set ID: a UUID. Optional prefixes ("PMID:",
# "doi:", https://doi.org/, "setid") are accepted.
_SOURCE_PATTERNS = (
    re.compile(r"^(pmid\s*:?\s*)?[1-9]\d{3,8}$", re.I),
    re.compile(r"^(doi\s*:?\s*|https?://(dx\.)?doi\.org/)?10\.\d{4,9}/\S+$", re.I),
    re.compile(r"^(set\s*id\s*[:=]?\s*)?[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I),
)

# Sourced PK values (field name = compute_pediatric_dose keyword); fm is sourced per pathway.
SOURCED_FIELDS = ("cl_adult_l_h", "vd_adult_l", "adult_dose_mg_per_day", "oral_bioavailability",
                  "toxic_dose_mg_per_kg_per_day", "effective_dose_mg_per_kg_per_day")

# Age sweep: fewer draws per point than the single-dose band, fixed seed, and the SAME curve
# draws at every age (common random numbers), so the band is smooth across age and a sweep
# point equals dose_uncertainty_interval(n_draws=SWEEP_DRAWS) for that child.
SWEEP_DRAWS = 400
SWEEP_PRETERM_GA_WEEKS = (24, 26, 28, 30, 32, 34, 36)   # newborns, day 0
SWEEP_TERM_POINTS = 33                                   # day 0, then log-spaced to 18 y
SWEEP_MAX_YEARS = 18.0
DAYS_PER_YEAR = 365.25


def looks_like_source(source: Optional[str]) -> bool:
    """True when `source` has the form of a PMID, a DOI or a DailyMed set ID."""
    s = (source or "").strip()
    return any(p.match(s) for p in _SOURCE_PATTERNS)


def sourced_values(pk: dict) -> Iterator[tuple[str, dict]]:
    """Every (name, {value, source}) the clinician supplied; pathways are named fm.<key>."""
    for f in SOURCED_FIELDS:
        if pk.get(f) is not None:
            yield f, pk[f]
    for pw, v in (pk.get("fm") or {}).items():
        yield f"fm.{pw}", v


def unsourced_fields(pk: dict) -> list[str]:
    """Names of the PK values whose source is missing or malformed (empty when all cited)."""
    return [name for name, v in sourced_values(pk) if not looks_like_source(v.get("source"))]


def _pk_kwargs(pk: dict) -> dict:
    """compute_pediatric_dose keyword arguments that come from the adult PK."""
    values = {name: v["value"] for name, v in sourced_values(pk)}
    kwargs = {f: values.get(f) for f in SOURCED_FIELDS}
    kwargs.update(drug=pk["drug"], target_metric=pk["target_metric"],
                  route=pk.get("route") or "iv",
                  fm={pw: v["value"] for pw, v in (pk.get("fm") or {}).items()})
    return kwargs


def engine_kwargs(pk: dict, child: dict) -> dict:
    """compute_pediatric_dose keyword arguments for a calculator request."""
    return dict(_pk_kwargs(pk), weight_kg=child["weight_kg"], age_years=child.get("age_years"),
                pma_weeks=child.get("pma_weeks"),
                gestational_age_weeks=child.get("gestational_age_weeks"),
                postnatal_age_weeks=child.get("postnatal_age_weeks"))


def _finite(x):
    """JSON has no Infinity/NaN: a blocked result's infinite half-life goes out as null."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_finite(v) for v in x]
    return x


def _ungraded(out: dict, pk: dict) -> dict:
    return _finite({**out, "graded": False, "pk_source": "user", "label": UNGRADED_LABEL,
                    "pk_sources": {name: v["source"] for name, v in sourced_values(pk)}})


def calculator_dose(pk: dict, child: dict) -> dict:
    """One child: the engine dose, its 90% parameter-uncertainty band, and the engine's flags.

    Raises ValueError (with the reason) for a request the engine refuses: unusable ages, or a
    pathway with no published maturation curve.
    """
    kwargs = engine_kwargs(pk, child)
    out = result_to_dict(compute_pediatric_dose(**kwargs))
    out["parameter_uncertainty"] = (None if out.get("blocked") else
                                    dose_uncertainty_interval(n_draws=INTERACTIVE_DRAWS, **kwargs))
    return _ungraded(out, pk)


def sweep_grid() -> list[dict]:
    """The fixed age grid: preterm newborns by gestation, then term from birth to 18 years."""
    pts = [{"gestational_age_weeks": float(ga), "postnatal_age_days": 0.0}
           for ga in SWEEP_PRETERM_GA_WEEKS]
    last = SWEEP_MAX_YEARS * DAYS_PER_YEAR
    n = SWEEP_TERM_POINTS - 1          # log-spaced from day 1 to 18 y, after day 0
    days = [0.0] + [math.exp(math.log(last) * i / (n - 1)) for i in range(n)]
    pts += [{"gestational_age_weeks": 40.0, "postnatal_age_days": d} for d in days]
    for p in pts:
        pna_w = p["postnatal_age_days"] / 7.0
        p.update(postnatal_age_weeks=pna_w, age_years=p["postnatal_age_days"] / DAYS_PER_YEAR,
                 pma_weeks=p["gestational_age_weeks"] + pna_w,
                 weight_kg=median_weight_kg(p["postnatal_age_days"], p["gestational_age_weeks"]))
    return pts


def curve_draws(pathways, n_draws: int, seed: int) -> list[dict]:
    """The maturation-curve sets dose_uncertainty_interval draws, in the same order."""
    rng = random.Random(seed)
    vary = set(pathways) & set(MATURATION)
    return [{k: (sample_curve(v, rng) if k in vary else v) for k, v in MATURATION.items()}
            for _ in range(n_draws)]


# A sweep is a pure function of its inputs, so repeat requests (a shared link opened twice,
# a re-render) are served from a small in-process LRU keyed by the canonical request. Not
# engine/pk_cache.py: that cache admits only cited live retrieval dossiers, by design.
SWEEP_CACHE_SIZE = 64


def calculator_sweep(pk: dict, n_draws: int = SWEEP_DRAWS, seed: int = DEFAULT_SEED) -> dict:
    """calculator_sweep_uncached, memoised on the canonical JSON of the inputs."""
    return copy.deepcopy(_cached_sweep(json.dumps(pk, sort_keys=True), n_draws, seed))


@lru_cache(maxsize=SWEEP_CACHE_SIZE)
def _cached_sweep(pk_json: str, n_draws: int, seed: int) -> dict:
    return calculator_sweep_uncached(json.loads(pk_json), n_draws, seed)


def calculator_sweep_uncached(pk: dict, n_draws: int = SWEEP_DRAWS,
                              seed: int = DEFAULT_SEED) -> dict:
    """Dose per kg across the age grid: p05/p50/p95 of the seeded draws, and weight-linear.

    Safety bounds are left out of the draws (as in dose_uncertainty_interval) so they do not
    truncate the band; they are returned for the chart instead. A point the engine blocks
    (e.g. oral with unknown F) has null quantiles. Raises ValueError like calculator_dose.
    """
    base = _pk_kwargs(pk)
    unbounded = {k: v for k, v in base.items() if k not in SAFETY_BOUNDS}
    draws = curve_draws(base["fm"], n_draws, seed)
    adult = base.get("adult_dose_mg_per_day")
    linear = adult / 70.0 if adult is not None else None
    points = []
    for p in sweep_grid():
        child = dict(unbounded, weight_kg=p["weight_kg"], age_years=p["age_years"],
                     gestational_age_weeks=p["gestational_age_weeks"],
                     postnatal_age_weeks=p["postnatal_age_weeks"])
        doses = [r.recommended_dose_mg_per_kg_per_day
                 for r in (compute_pediatric_dose(maturation=c, **child) for c in draws)]
        doses = [d for d in doses if d is not None]
        q = _quantiles(doses) or {"p05": None, "p50": None, "p95": None}
        points.append({**p, **q, "weight_linear": linear})
    out = {
        "kind": ("Engine dose per kg across age at median weight-for-age, 90% "
                 "parameter-uncertainty band (maturation TM50/Hill only)"),
        "units": "mg/kg/day",
        "level": 0.90, "n_draws": n_draws, "seed": seed,
        "points": points,
        "weight_linear_basis": "adult dose / 70 kg at every age (naive linear scaling)",
        "toxic_dose_mg_per_kg_per_day": base.get("toxic_dose_mg_per_kg_per_day"),
        "effective_dose_mg_per_kg_per_day": base.get("effective_dose_mg_per_kg_per_day"),
        "growth_reference": GROWTH_CITATIONS,
    }
    return _ungraded(out, pk)
